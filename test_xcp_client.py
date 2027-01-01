import argparse
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from uuid import uuid4

import can

from xcp_client import find_a2l, load_measurements, read_measurements


A2L = """
ASAP2_VERSION 1 70
/begin PROJECT Demo ""
    /begin MODULE Demo ""
        /begin MOD_COMMON ""
            BYTE_ORDER MSB_LAST
        /end MOD_COMMON
        /begin MEASUREMENT Flag "" UWORD NO_COMPU_METHOD 0 0 0 1
            ECU_ADDRESS 0x1020
            ECU_ADDRESS_EXTENSION 3
            BYTE_ORDER MSB_FIRST
            BIT_MASK 0x100
        /end MEASUREMENT
        /begin MEASUREMENT Counter "" A_UINT64 NO_COMPU_METHOD 0 0 0 1000
            ECU_ADDRESS 0x1040
        /end MEASUREMENT
        /begin MEASUREMENT NoAddress "" UBYTE NO_COMPU_METHOD 0 0 0 255
        /end MEASUREMENT
    /end MODULE
/end PROJECT
"""


class XcpClientTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        self.workspace = folder / "Demo"
        self.workspace.mkdir()
        self.a2l = folder / "Demo_Device_Application_merge.a2l"
        self.a2l.write_text(A2L, encoding="ascii")

    def test_finds_adjacent_workspace_a2l_but_rejects_ambiguity(self):
        self.assertEqual(find_a2l(self.workspace), self.a2l)
        (self.workspace / self.a2l.name).touch()
        with self.assertRaisesRegex(ValueError, "Multiple merged A2L files"):
            find_a2l(self.workspace)

    def test_rejects_measurements_without_a_readable_address(self):
        for name, error in (("Unknown", "measurement not found"), ("NoAddress", "missing ECU_ADDRESS")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, error):
                load_measurements(self.a2l, [name])

    def test_reads_masked_and_block_mode_values_over_virtual_can(self):
        measurements = load_measurements(self.a2l, ["Flag", "Counter"])
        channel = uuid4().hex
        args = argparse.Namespace(
            interface="virtual", channel=channel, bitrate=1_000_000, can_config_context=None,
            master_id=2045, slave_id=2046, extended_id=False, timeout=2.0,
        )
        exchanges = (
            (b"\xff\x00", (b"\xff\x00\x40\x08\x08\x00\x01\x01",)),
            (b"\xf4\x02\x00\x03\x20\x10\x00\x00", (b"\xff\x01\x00",)),
            (b"\xf6\x00\x00\x00\x40\x10\x00\x00", (b"\xff",)),
            (b"\xf5\x08", (b"\xff\x2a\x00\x00\x00\x00\x00\x00", b"\xff\x00")),
            (b"\xfe", (b"\xff",)),
        )

        def respond(bus):
            for request, responses in exchanges:
                message = bus.recv(2.0)
                self.assertIsNotNone(message)
                self.assertEqual(message.arbitration_id, 2045)
                self.assertFalse(message.is_extended_id)
                self.assertEqual(bytes(message.data), request)
                for data in responses:
                    bus.send(can.Message(arbitration_id=2046, is_extended_id=False, data=data))

        with can.Bus(interface="virtual", channel=channel, ignore_config=True) as ecu:
            with ThreadPoolExecutor(max_workers=1) as executor:
                responder = executor.submit(respond, ecu)
                with redirect_stdout(StringIO()) as output:
                    read_measurements(args, measurements)
                responder.result()
        self.assertEqual(output.getvalue(), "Flag = 1\nCounter = 42\n")


if __name__ == "__main__":
    unittest.main()
