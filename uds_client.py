"""Read diagnostic messages from an ECU over UDS.

This client speaks UDS (Unified Diagnostic Services, ISO 14229) on top of
ISO-TP (ISO 15765-2) transport, carried over a python-can bus. It can discover
a socketcand bus through its beacon or connect directly to a Peak-System (PCAN)
adapter.

The script performs two common "read" diagnostic operations:

1. Read Diagnostic Trouble Codes (DTCs) that are confirmed and stored.
2. Read a selection of Data Identifiers (DIDs), for example the VIN.

Run with ``--help`` to see the available options.
"""

from __future__ import annotations

import argparse
import logging

import can
import can.interfaces.socketcand
import isotp
import udsoncan
from udsoncan import Dtc
from udsoncan.client import Client
from udsoncan.connections import PythonIsoTpConnection
from udsoncan.exceptions import (
    ConfigError,
    InvalidResponseException,
    NegativeResponseException,
    TimeoutException,
    UnexpectedResponseException,
)
from udsoncan.services import DiagnosticSessionControl

# Default physical addressing identifiers for a single ECU. Many vehicles use
# 0x7E0 for the tester request and 0x7E8 for the ECU response.
DEFAULT_TX_ID = 0x18DA03FA
DEFAULT_RX_ID = 0x18DAFA03

# Default Data Identifiers to read. 0xF190 is the standardised VIN identifier.
DEFAULT_DIDS = [
    0xF18A,  # System supplier identifier
    0xF18C,  # ECU manufacturing data
    0xF192,  # ECU software number
    0xF19E,  # Vehicle manufacturer specific DID
    0xF186,  # Active diagnostic session
    0xF190,  # Vehicle identification number (VIN)
]

# Supported CAN back ends. ``socketcand`` is discovered via the beacon, whereas
# ``pcan`` talks directly to a Peak-System (PCAN) adapter.
SOCKETCAND = "socketcand"
PCAN = "pcan"

# Default PCAN channel and bit rate used when no overrides are supplied.
DEFAULT_PCAN_CHANNEL = "PCAN_USBBUS1"
DEFAULT_BITRATE = 250000

logger = logging.getLogger("uds_client")


def parse_write_did(value: str) -> tuple[int, bytes]:
    """Parse a ``DID:HEXBYTES`` argument into a (DID, payload) pair.

    For example ``0xF198:01020304`` becomes ``(0xF198, b"\\x01\\x02\\x03\\x04")``.
    """
    try:
        did_text, separator, hex_text = value.partition(":")
        did = int(did_text, 0)
        payload = bytes.fromhex(hex_text)
        if not separator or not payload:
            raise ValueError("missing payload")
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"expected DID:HEXBYTES (e.g. 0xF198:01020304), got '{value}'"
        ) from error
    return did, payload


class RawCodec(udsoncan.DidCodec):
    """A permissive codec that returns the raw payload for any Data Identifier.

    Registering this as the ``default`` codec allows arbitrary DIDs to be read
    without declaring their structure in advance.
    """

    def encode(self, val: bytes) -> bytes:
        return bytes(val)

    def decode(self, payload: bytes) -> bytes:
        return bytes(payload)

    def __len__(self) -> int:
        raise udsoncan.DidCodec.ReadAllRemainingData


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--interface",
        choices=[SOCKETCAND, PCAN],
        default=SOCKETCAND,
        help=f"CAN back end to use (default: {SOCKETCAND}).",
    )
    parser.add_argument(
        "--channel",
        help=(
            "CAN channel. For socketcand this selects a beacon result "
            "(defaults to the first); for pcan this is the adapter channel "
            f"(defaults to {DEFAULT_PCAN_CHANNEL})."
        ),
    )
    parser.add_argument(
        "--bitrate",
        type=int,
        default=DEFAULT_BITRATE,
        help=(
            "CAN bit rate in bits per second "
            f"(PCAN only, default: {DEFAULT_BITRATE})."
        ),
    )
    parser.add_argument(
        "--beacon-timeout",
        type=int,
        default=6200,
        help="Time in milliseconds to wait for a socketcand beacon (default: 6200).",
    )
    parser.add_argument(
        "--tx-id",
        type=lambda value: int(value, 0),
        default=DEFAULT_TX_ID,
        help="Tester request arbitration identifier (e.g. 0x7E0).",
    )
    parser.add_argument(
        "--rx-id",
        type=lambda value: int(value, 0),
        default=DEFAULT_RX_ID,
        help="ECU response arbitration identifier (e.g. 0x7E8).",
    )
    parser.add_argument(
        "--extended-id",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Use 29-bit extended CAN identifiers instead of 11-bit.",
    )
    parser.add_argument(
        "--did",
        dest="dids",
        action="append",
        type=lambda value: int(value, 0),
        help=(
            "Data Identifier to read (repeatable). "
            "If omitted, reads the write targets or, if no writes were "
            "requested, the default DID list."
        ),
    )
    parser.add_argument(
        "--write-did",
        dest="write_dids",
        action="append",
        type=parse_write_did,
        metavar="DID:HEXBYTES",
        help=(
            "Data Identifier and payload to write (repeatable), for example "
            "0xF198:01020304. Writes are performed before the reads. Most "
            "ECUs require a non-default session (see --session) and possibly "
            "security access before accepting a write."
        ),
    )
    parser.add_argument(
        "--session",
        type=lambda value: int(value, 0),
        help=(
            "Diagnostic session to open before reading (e.g. 0x03 for the "
            "extended diagnostic session). When omitted, no session change "
            "is requested and the ECU remains in its default session."
        ),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=2.0,
        help="Per-request timeout in seconds.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose logging of the UDS exchange.",
    )
    return parser.parse_args()


def find_bus_config(args: argparse.Namespace) -> dict:
    """Build a python-can bus configuration for the selected back end.

    For ``socketcand`` the configuration is discovered through the beacon,
    optionally filtered by ``--channel``. For ``pcan`` an explicit channel and
    bit rate are used to address a Peak-System adapter directly.
    """
    if args.interface == PCAN:
        return {
            "interface": "pcan",
            "channel": args.channel or DEFAULT_PCAN_CHANNEL,
            "bitrate": args.bitrate,
        }

    # Discover socketcand interfaces from UDP multicast beacon messages
    # received on port 42000. They repeat every 3.1 seconds; wait long
    # enough to catch at least one of them.
    configs = can.interfaces.socketcand.detect_beacon(timeout_ms=args.beacon_timeout)
    if not configs:
        raise RuntimeError(
            "No socketcand beacon was detected within " f"{args.beacon_timeout} ms."
        )

    if args.channel is None:
        return configs[0]

    config = next((c for c in configs if c.get("channel") == args.channel), None)
    if config is None:
        available = ", ".join(sorted(c.get("channel", "?") for c in configs))
        raise RuntimeError(
            f"SocketCAN channel '{args.channel}' was not found in the beacon. "
            f"Available channels: {available}."
        )
    return config


def build_isotp_address(args: argparse.Namespace) -> isotp.Address:
    """Build the ISO-TP physical addressing scheme from the arguments."""
    addressing = (
        isotp.AddressingMode.Normal_29bits
        if args.extended_id
        else isotp.AddressingMode.Normal_11bits
    )
    return isotp.Address(addressing, txid=args.tx_id, rxid=args.rx_id)


def open_diagnostic_session(client: Client, session: int) -> None:
    """Open the requested diagnostic session (service 0x10).

    Non-default sessions expire after the S3 timeout (typically five seconds
    of inactivity), after which the ECU reverts to the default session.
    """
    response = client.change_session(session)
    session_echo = response.service_data.session_echo
    name = DiagnosticSessionControl.Session.get_name(session_echo)
    print(f"Opened diagnostic session {session_echo:#04x} ({name}).")


def read_dtcs(client: Client) -> None:
    """Read and print confirmed Diagnostic Trouble Codes."""
    status_mask = Dtc.Status(confirmed=True).get_byte_as_int()
    response = client.get_dtc_by_status_mask(status_mask)
    dtcs = response.service_data.dtcs

    if not dtcs:
        print("No confirmed DTCs are stored.")
        return

    print(f"Confirmed DTCs ({len(dtcs)}):")
    for dtc in dtcs:
        status = dtc.status.get_byte_as_int()
        wir_set = bool(status & 0x80)  # Warning Indicator Requested
        tnctoc_set = bool(status & 0x40)  # Test Not Completed This Operation Cycle
        tfslc_set = bool(status & 0x20)  # Test Failed Since Last Clear
        tncslc_set = bool(status & 0x10)  # Test Not Completed Since Last Clear
        conf_set = bool(status & 0x08)  # Confirmed
        pd_set = bool(status & 0x04)  # Pending
        tftoc_set = bool(status & 0x02)  # Test Failed This Operation Cycle
        tf_set = bool(status & 0x01)  # Test Failed
        set_flags = []
        if wir_set:
            set_flags.append("WIR(bit 7)")
        if tnctoc_set:
            set_flags.append("TNCTOC(bit 6)")
        if tfslc_set:
            set_flags.append("TFSLC(bit 5)")
        if tncslc_set:
            set_flags.append("TNCSLC(bit 4)")
        if conf_set:
            set_flags.append("CONF(bit 3)")
        if pd_set:
            set_flags.append("PD(bit 2)")
        if tftoc_set:
            set_flags.append("TFTOC(bit 1)")
        if tf_set:
            set_flags.append("TF(bit 0)")

        print(
            f"  {dtc.id:#08x}  status={status:#04x}"
            + ("  " + "  ".join(set_flags) if set_flags else "")
        )


def read_data_identifiers(client: Client, dids: list[int]) -> None:
    """Read and print the raw payload for each requested Data Identifier."""
    for did in dids:
        try:
            value = client.read_data_by_identifier_first(did)
        except NegativeResponseException as error:
            print(f"DID {did:#06x}: negative response ({error.response.code_name}).")
            continue

        if value is None:
            print(f"DID {did:#06x}: no data returned.")
            continue

        payload = bytes(value)
        printable = payload.decode("ascii", errors="replace")
        print(f"DID {did:#06x}: {payload.hex(' ')}  ('{printable}')")


def write_data_identifiers(client: Client, writes: list[tuple[int, bytes]]) -> bool:
    """Attempt each write and return whether all were accepted."""
    all_accepted = True
    for did, payload in writes:
        try:
            client.write_data_by_identifier(did, payload)
        except NegativeResponseException as error:
            logger.error("Write to DID %#06x rejected: %s.", did, error.response.code_name)
            all_accepted = False
            continue

        print(f"DID {did:#06x}: wrote {payload.hex(' ')}.")
    return all_accepted


def main() -> int:
    """Open the bus, run the UDS exchanges, and tidy up."""
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(name)s: %(message)s",
    )

    try:
        bus_config = find_bus_config(args)
    except RuntimeError as error:
        logger.error("%s", error)
        return 1

    logger.info("Using bus configuration: %s", bus_config)

    address = build_isotp_address(args)
    isotp_params = {"blocking_send": True}
    exit_code = 0

    with can.Bus(**bus_config) as bus:
        notifier = can.Notifier(bus, listeners=[])
        stack = isotp.NotifierBasedCanStack(
            bus=bus,
            notifier=notifier,
            address=address,
            params=isotp_params,
        )
        connection = PythonIsoTpConnection(stack)

        config = dict(udsoncan.configs.default_client_config)
        config["request_timeout"] = args.timeout
        config["p2_timeout"] = args.timeout
        config["data_identifiers"] = {"default": RawCodec}

        try:
            with Client(connection, config=config) as client:
                # Open the diagnostic session if specified in the
                # arguments. If a diagnostic session is specified, open
                # it before performing any reads or writes. UDS defines
                # several diagnostic sessions, each with different
                # capabilities. The extended diagnostic session (session
                # 3) allows for more advanced diagnostic operations,
                # such as reading and writing extended data identifiers.
                if args.session is not None:
                    open_diagnostic_session(client, args.session)

                # Write the specified data identifiers if any were provided.
                # The function returns a boolean indicating success. If any write
                # fails, set the exit code to 1.
                if args.write_dids and not write_data_identifiers(client, args.write_dids):
                    exit_code = 1

                # Read the Diagnostic Trouble Codes (DTCs) after attempting writes.
                # If the read is rejected, log the error and set the exit code to 1.
                try:
                    read_dtcs(client)
                except NegativeResponseException as error:
                    logger.error("DTC read rejected: %s.", error.response.code_name)
                    exit_code = 1

                # Determine which data identifiers to read. If `--did` is specified,
                # use those. Otherwise, if any writes were requested, read the write
                # targets. If neither is provided, fall back to the default DID list.
                if args.dids is not None:
                    dids = args.dids
                elif args.write_dids:
                    dids = [did for did, _ in args.write_dids]
                else:
                    dids = DEFAULT_DIDS
                read_data_identifiers(client, dids)
        except (
            TimeoutException,
            InvalidResponseException,
            UnexpectedResponseException,
            NegativeResponseException,
            ConfigError,
        ) as error:
            logger.error("UDS exchange failed: %s", error)
            return 1
        finally:
            notifier.stop()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
