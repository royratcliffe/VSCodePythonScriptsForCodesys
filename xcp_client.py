"""Read named scalar A2L measurements over XCP on CAN.

Resolve measurement addresses and data types from the A2L before opening the
python-can bus. Read each measurement once and print its raw value; no
engineering-unit conversion, calibration writes or DAQ are performed.
"""

from __future__ import annotations

import argparse
import logging
import math
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import can
from construct import ConstructError
from pya2l import import_a2l, model
from pyxcp import Master, types
from pyxcp.config import create_application_from_config

DEFAULT_MASTER_ID = 2045
DEFAULT_SLAVE_ID = 2046
DEFAULT_BITRATE = 1_000_000
FORMATS = {
    "UBYTE": "B", "SBYTE": "b", "UWORD": "H", "SWORD": "h",
    "ULONG": "I", "SLONG": "i", "A_UINT64": "Q", "A_INT64": "q",
    "FLOAT16_IEEE": "e", "FLOAT32_IEEE": "f", "FLOAT64_IEEE": "d",
}
BYTE_ORDERS = {"MSB_LAST": "<", "MSB_FIRST": ">"}


def find_a2l(workspace: Path) -> Path:
    """Find a single ``<workspace>_*_Application_merge.a2l`` file.

    Search both the workspace and its parent. If more than one matches,
    require an explicit path rather than guessing which matches the ECU.
    """
    prefix = workspace.name.casefold() + "_"
    suffix = "_application_merge.a2l"
    matches = sorted(
        path
        for directory in (workspace, workspace.parent)
        for path in directory.glob("*.a2l")
        if path.is_file() and path.name.casefold().startswith(prefix)
        and path.name.casefold().endswith(suffix)
    )
    if not matches:
        raise FileNotFoundError(
            f"No {workspace.name}_*_Application_merge.a2l in {workspace} or "
            f"{workspace.parent}; pass --a2l."
        )
    if len(matches) != 1:
        candidates = ", ".join(map(str, matches))
        raise ValueError(f"Multiple merged A2L files found; pass --a2l: {candidates}")
    return matches[0]


@dataclass(frozen=True)
class Measurement:
    """Address and decoding metadata detached from the in-memory A2L database.

    ``extension`` is the XCP address extension byte. ``format`` is the
    ``struct`` type code without a byte-order prefix. If ``byte_order`` is
    unset, use the byte order reported by the ECU. ``mask`` selects bits from
    integer storage, with the lowest selected bit becoming bit zero.
    """

    name: str
    address: int
    extension: int
    format: str
    byte_order: str | None
    mask: int | None

    @classmethod
    def from_a2l(cls, item: model.Measurement) -> Measurement:
        """Validate that a named A2L measurement can be read as one scalar."""
        if item.ecu_address is None:
            raise ValueError(f"{item.name}: missing ECU_ADDRESS")
        address = item.ecu_address.address
        extension = item.ecu_address_extension.extension if item.ecu_address_extension else 0
        if not (0 <= address <= 0xFFFFFFFF and 0 <= extension <= 0xFF):
            raise ValueError(f"{item.name}: ECU address or extension out of range")
        if (
            item.array_size is not None or item.matrix_dim is not None
            or item.virtual is not None or item.bit_operation is not None
            or (item.address_type is not None and item.address_type.addressType != "DIRECT")
        ):
            raise ValueError(f"{item.name}: expected a directly addressed scalar measurement")
        fmt = FORMATS.get(item.datatype)
        if fmt is None:
            raise ValueError(f"{item.name}: unsupported A2L datatype {item.datatype}")
        common = item.module.mod_common
        # A measurement-level override takes precedence over the module default.
        order = item.byte_order or (common.byte_order if common is not None else None)
        if order is not None and order.byteOrder not in BYTE_ORDERS:
            raise ValueError(f"{item.name}: unsupported A2L byte order {order.byteOrder}")
        mask = item.bit_mask.mask if item.bit_mask is not None else None
        if mask is not None and (
            fmt in "efd" or not 0 < mask < 1 << (8 * struct.calcsize("<" + fmt))
        ):
            raise ValueError(f"{item.name}: invalid BIT_MASK for {item.datatype}")
        byte_order = BYTE_ORDERS[order.byteOrder] if order is not None else None
        return cls(item.name, address, extension, fmt, byte_order, mask)

    def read(self, xcp: Master) -> int | float:
        """Fetch and decode one raw value from a connected byte-addressed ECU."""
        slave = xcp.slaveProperties
        order = self.byte_order or ("<" if slave.byteOrder == types.ByteOrder.INTEL else ">")
        codec = struct.Struct(order + self.format)
        size = codec.size
        # One response byte is reserved for the XCP packet identifier.
        if size <= slave.maxCto - 1:
            payload = xcp.shortUpload(size, self.address, self.extension)
        elif slave.slaveBlockMode:
            # Set the transfer address, then collect the value across responses.
            # The final CAN frame may contain padding beyond the requested size.
            xcp.setMta(self.address, self.extension)
            payload = xcp.upload(size)[:size]
        else:
            raise ValueError(f"{self.name}: reading {size} bytes requires XCP slave block mode")
        if len(payload) != size:
            raise ValueError(f"{self.name}: expected {size} data bytes, got {len(payload)}")
        if self.mask is not None:
            word = int.from_bytes(payload, "little" if order == "<" else "big")
            # Dividing by the lowest set bit right-aligns the masked field.
            low_bit = self.mask & -self.mask
            return (word & self.mask) // low_bit
        return codec.unpack(payload)[0]


def load_measurements(path: Path, names: list[str]) -> list[Measurement]:
    """Resolve exact names in request order without creating an on-disk database.

    Missing names and names shared by multiple A2L modules are errors, so an
    ambiguous address is never used for an ECU read.
    """
    if not path.is_file():
        raise FileNotFoundError(f"A2L file not found: {path}")
    with import_a2l(str(path), in_memory=True, progress_bar=False, loglevel="ERROR") as session:
        measurements = []
        for name in names:
            matches = session.query(model.Measurement).filter_by(name=name).limit(2).all()
            if not matches:
                raise ValueError(f"{path}: measurement not found: {name}")
            if len(matches) != 1:
                raise ValueError(f"{path}: ambiguous measurement name: {name}")
            measurements.append(Measurement.from_a2l(matches[0]))
    return measurements


def read_measurements(args: argparse.Namespace, measurements: list[Measurement]) -> None:
    """Open one CAN bus and one XCP session for all requested reads."""
    # pyXCP encodes extended IDs with bit 31 set, outside the 29-bit CAN ID.
    id_flag = 0x80000000 if args.extended_id else 0
    app = create_application_from_config(
        {
            # Use pyXCP's direct command API so protocol errors reach the CLI.
            "General": {"disable_error_handling": True, "stim_support": False},
            "Transport": {"CAN": {
                "can_id_master": args.master_id | id_flag,
                "can_id_slave": args.slave_id | id_flag,
            }},
        },
        # This controls pyXCP logging, not the A2L parser or measurement output.
        log_level=logging.WARNING,
    )
    app.transport.timeout = args.timeout
    with can.Bus(
        interface=args.interface, channel=args.channel, bitrate=args.bitrate,
        config_context=args.can_config_context,
    ) as bus, Master("can", app, transport_layer_interface=bus) as xcp:
        xcp.connect()
        try:
            # XCP lengths are in address elements; read() passes byte counts.
            if xcp.slaveProperties.bytesPerElement != 1:
                raise ValueError("The XCP target must use byte address granularity")
            for measurement in measurements:
                print(f"{measurement.name} = {measurement.read(xcp)}")
        finally:
            xcp.disconnect()


def main() -> int:
    """Validate CLI settings, resolve measurements and report read failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", nargs="+", help="Exact A2L MEASUREMENT names")
    parser.add_argument("--a2l", type=Path, help="Override the workspace's merged A2L file")
    parser.add_argument("--interface", required=True, help="python-can back end, e.g. pcan")
    parser.add_argument("--channel", required=True, help="CAN channel name or numeric index")
    parser.add_argument("--can-config-context", help="Named python-can configuration section")
    parser.add_argument("--bitrate", type=int, default=DEFAULT_BITRATE,
                        help=f"CAN bitrate (default: {DEFAULT_BITRATE})")
    parser.add_argument("--master-id", type=lambda s: int(s, 0), default=DEFAULT_MASTER_ID,
                        help=f"CAN request ID (default: {DEFAULT_MASTER_ID})")
    parser.add_argument("--slave-id", type=lambda s: int(s, 0), default=DEFAULT_SLAVE_ID,
                        help=f"CAN response ID (default: {DEFAULT_SLAVE_ID})")
    parser.add_argument("--extended-id", action="store_true", help="Use 29-bit CAN IDs")
    parser.add_argument("--timeout", type=float, default=1.0,
                        help="XCP response timeout in seconds (default: 1)")
    args = parser.parse_args()
    if args.channel.isascii() and args.channel.isdecimal():
        args.channel = int(args.channel)

    max_id = 0x1FFFFFFF if args.extended_id else 0x7FF
    if not all(0 <= can_id <= max_id for can_id in (args.master_id, args.slave_id)):
        parser.error(f"CAN IDs must be in the range 0 to {max_id:#x}")
    if args.master_id == args.slave_id:
        parser.error("Master and slave CAN IDs must differ")
    if args.bitrate <= 0 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("Bitrate and timeout must be positive and finite")
    try:
        path = args.a2l.expanduser() if args.a2l else find_a2l(Path.cwd())
        read_measurements(args, load_measurements(path, args.measurements))
    except (OSError, ValueError, can.CanError, ConstructError, types.FrameSizeError,
            types.XcpResponseError, types.XcpTimeoutError) as error:
        print(f"xcp_client: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
