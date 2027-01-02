import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fix_a2l_measurements import repair


class RepairTests(unittest.TestCase):
    def test_repairs_missing_end_before_next_measurement(self):
        """Close the first measurement before the next, preserving CRLF bytes."""
        original = b'/begin MEASUREMENT first ""\r\n value\r\n\r\n/begin MEASUREMENT second ""\r\n/end MEASUREMENT\r\n'
        expected = b'/begin MEASUREMENT first ""\r\n value\r\n\r\n/end MEASUREMENT\r\n/begin MEASUREMENT second ""\r\n/end MEASUREMENT\r\n'
        repaired, count = repair(original)
        self.assertEqual((repaired, count), (expected, 1))
        # A second pass must not insert another marker into an already repaired file.
        self.assertEqual(repair(repaired), (expected, 0))

    def test_handles_nested_blocks_and_next_module_block(self):
        """Keep IF_DATA inside the measurement, but close it before COMPU_METHOD."""
        original = (
            b'/begin MODULE m ""\n/begin MEASUREMENT m ""\n'
            b'/begin IF_DATA x\n/end IF_DATA\n/begin COMPU_METHOD c ""\n'
            b'/end COMPU_METHOD\n/end MODULE\n'
        )
        expected = original.replace(b'/begin COMPU_METHOD', b'/end MEASUREMENT\n/begin COMPU_METHOD')
        self.assertEqual(repair(original), (expected, 1))

    def test_ignores_directives_in_comments_and_strings(self):
        """Ignore marker-like text in quoted strings and both comment styles."""
        original = (
            b'/begin MEASUREMENT m "/begin MEASUREMENT ignored"\n'
            b'/* /end MEASUREMENT */\n// /begin MEASUREMENT ignored\n'
            b'/end MEASUREMENT\n'
        )
        self.assertEqual(repair(original), (original, 0))

    def test_repairs_at_end_of_file_and_before_parent_end(self):
        """Close at EOF or before the enclosing module, using the existing line ending."""
        # A file without a newline still needs a separator before the new marker.
        self.assertEqual(repair(b'/begin MEASUREMENT m ""'), (b'/begin MEASUREMENT m ""\n/end MEASUREMENT\n', 1))
        self.assertEqual(
            repair(b'/begin MEASUREMENT m ""\r\n value'),
            (b'/begin MEASUREMENT m ""\r\n value\r\n/end MEASUREMENT\r\n', 1),
        )
        original = b'/begin MODULE m ""\n/begin MEASUREMENT m ""\n/end MODULE\n'
        self.assertEqual(repair(original), (original.replace(b'/end MODULE', b'/end MEASUREMENT\n/end MODULE'), 1))

    def test_command_overwrites_existing_output_but_preserves_input(self):
        """The CLI writes a new output and replaces it on subsequent runs."""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.a2l"
            destination = Path(directory) / "output.a2l"
            original = b'/begin MEASUREMENT m ""\n'
            source.write_bytes(original)
            command = [sys.executable, str(Path(__file__).with_name("fix_a2l_measurements.py")), str(source), str(destination)]
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(destination.read_bytes(), original + b'/end MEASUREMENT\n')
            destination.write_bytes(b"old output")
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(destination.read_bytes(), original + b'/end MEASUREMENT\n')
            self.assertEqual(source.read_bytes(), original)

    def test_command_rejects_input_as_output(self):
        """Do not overwrite the source when the output refers to the same file."""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.a2l"
            original = b'/begin MEASUREMENT m ""\n'
            source.write_bytes(original)
            command = [sys.executable, str(Path(__file__).with_name("fix_a2l_measurements.py")), str(source), str(source)]
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(source.read_bytes(), original)

    def test_rejects_other_unbalanced_blocks(self):
        """Do not silently repair mismatched blocks or unterminated lexical tokens."""
        with self.assertRaisesRegex(ValueError, "Unmatched"):
            repair(b'/begin MODULE m ""\n/end PROJECT\n')
        with self.assertRaisesRegex(ValueError, "Unclosed"):
            repair(b'/begin MODULE m ""\n')
        with self.assertRaisesRegex(ValueError, "Unterminated"):
            repair(b'/* /begin MEASUREMENT')
        with self.assertRaisesRegex(ValueError, "Unterminated"):
            repair(b'/begin MEASUREMENT m "unterminated\\"')


if __name__ == "__main__":
    unittest.main()
