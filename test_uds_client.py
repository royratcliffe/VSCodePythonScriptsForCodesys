import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import DEFAULT, Mock, call, patch

try:
    import uds_client
    from udsoncan import Response
    from udsoncan.exceptions import NegativeResponseException
    from udsoncan.services import ReadDTCInformation, WriteDataByIdentifier
except ModuleNotFoundError as error:
    if error.name not in {"can", "isotp", "udsoncan"}:
        raise
    raise unittest.SkipTest("Install requirements.txt to run the UDS client tests") from error


class UdsClientTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(spec=uds_client.Client)
        self.client.get_dtc_by_status_mask.return_value = SimpleNamespace(
            service_data=SimpleNamespace(dtcs=[])
        )
        self.client.read_data_by_identifier_first.return_value = b"data"

    def run_client(self, *args):
        argv = ["uds_client.py", "--interface", "pcan", *args]
        with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
            with patch.multiple(uds_client.can, Bus=DEFAULT, Notifier=DEFAULT):
                with patch.object(uds_client.isotp, "NotifierBasedCanStack"):
                    with patch.multiple(
                        uds_client, PythonIsoTpConnection=DEFAULT, Client=DEFAULT
                    ) as mocks:
                        mocks["Client"].return_value.__enter__.return_value = self.client
                        return uds_client.main()

    def test_explicit_dids_take_precedence_over_write_targets(self):
        self.assertEqual(self.run_client("--write-did", "0xd001:01 02", "--did", "0xf190"), 0)
        self.client.write_data_by_identifier.assert_called_once_with(0xD001, b"\x01\x02")
        self.client.read_data_by_identifier_first.assert_called_once_with(0xF190)

    def test_rejected_write_fails_after_remaining_operations(self):
        self.client.write_data_by_identifier.side_effect = [
            NegativeResponseException(
                Response(service=WriteDataByIdentifier, code=Response.Code.SecurityAccessDenied)
            ),
            None,
        ]
        with self.assertLogs("uds_client", level="ERROR") as logs:
            result = self.run_client("--write-did", "0xd001:01", "--write-did", "0xd002:02")
        self.assertEqual(result, 1)
        self.assertIn("SecurityAccessDenied", "\n".join(logs.output))
        self.assertEqual(
            self.client.write_data_by_identifier.call_args_list,
            [call(0xD001, b"\x01"), call(0xD002, b"\x02")],
        )
        self.assertEqual(
            self.client.read_data_by_identifier_first.call_args_list,
            [call(0xD001), call(0xD002)],
        )

    def test_rejected_dtc_request_does_not_prevent_readback(self):
        self.client.get_dtc_by_status_mask.side_effect = NegativeResponseException(
            Response(service=ReadDTCInformation, code=Response.Code.ServiceNotSupported)
        )
        with self.assertLogs("uds_client", level="ERROR") as logs:
            result = self.run_client("--write-did", "0xd001:01")
        self.assertEqual(result, 1)
        self.assertIn("ServiceNotSupported", "\n".join(logs.output))
        self.client.write_data_by_identifier.assert_called_once_with(0xD001, b"\x01")
        self.client.read_data_by_identifier_first.assert_called_once_with(0xD001)


if __name__ == "__main__":
    unittest.main()
