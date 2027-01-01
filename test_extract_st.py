import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from extract_st import extract, write_st_file
from extract_st import main as extract_main
from st import ACTION_TYPE_GUID, TRANSITION_TYPE_GUID
from update_st import update_object
from update_st import main as update_main


class ActionExtractionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "project"
        self.object_path = self.root / "main_123" / "init_456" / "456.object"
        self.object_path.parent.mkdir(parents=True)
        self.output = Path(temporary.name) / "st"

    def write_object(
        self, text, type_guid=ACTION_TYPE_GUID, name="Initialise", path=None, parent=None
    ):
        data = {
            "payload": {
                "meta": {"Graph": {"@Value": {
                    "Name": "(string)" + name,
                    "TypeGuid": type_guid,
                }}},
                "object": {"Graph": {"@Value": {
                    "Implementation": {"@Value": {"TextDocument": {"@Value": {
                        "TextBlobForSerialisation": "(string)" + text,
                    }}}},
                }}},
            },
        }
        if parent is not None:
            data["payload"]["meta"]["Graph"]["@Value"]["ParentGuid"] = f"(Guid){UUID(parent.stem)}"
        object_path = path or self.object_path
        object_path.parent.mkdir(parents=True, exist_ok=True)
        object_path.write_text(json.dumps(data), encoding="utf-8")

    def extract_file(self):
        name, sections = extract(self.object_path, self.root)
        with redirect_stdout(StringIO()):
            return write_st_file(self.output, name, sections)

    def object_text(self, path=None):
        data = json.loads((path or self.object_path).read_text(encoding="utf-8"))
        return data["payload"]["object"]["Graph"]["@Value"]["Implementation"]["@Value"][
            "TextDocument"
        ]["@Value"]["TextBlobForSerialisation"]

    def test_action_file_round_trips_and_accepts_edits(self):
        self.write_object("value := 1;")
        output = self.extract_file()
        self.assertEqual(
            output.read_text(encoding="utf-8"),
            "(* --- Implementation --- *)\nvalue := 1;",
        )
        self.assertEqual(update_object(self.object_path, output, self.root)[1], 0)
        output.write_text(
            "(* --- Implementation --- *)\nvalue := 2;",
            encoding="utf-8",
        )
        self.assertEqual(update_object(self.object_path, output, self.root)[1], 1)
        self.assertEqual(self.object_text(), "(string)value := 2;")

    def test_empty_action_and_trailing_newlines_round_trip(self):
        for body in (
            "",
            "\n",
            "\nvalue := 1;",
            "value := 1;\n",
            "value := 1;\n\n",
            "(* --- Initialisation --- *)\nvalue := 1;",
            "(* --- Implementation --- *)\r\nvalue := 1;\r\n\r\n",
        ):
            with self.subTest(body=body):
                self.write_object(body)
                output = self.extract_file()
                self.assertEqual(update_object(self.object_path, output, self.root)[1], 0)
                self.assertEqual(self.object_text(), "(string)" + body)

    def test_non_action_still_gets_a_final_newline(self):
        self.write_object("body", "(Guid)other")
        output = self.extract_file()
        self.assertEqual(output.read_text(encoding="utf-8"), "(* --- Implementation --- *)\nbody")
        update_object(self.object_path, output, self.root)
        self.assertEqual(self.object_text(), "(string)body\n")

    def test_action_and_transition_objects_are_written_to_separate_files(self):
        self.write_object("action body", name="Initialise")
        action_output = self.extract_file()

        transition_path = self.root / "main_123" / "transition_789" / "789.object"
        self.write_object(
            "condition := TRUE;",
            TRANSITION_TYPE_GUID,
            name="Ready",
            path=transition_path,
        )
        name, sections = extract(transition_path, self.root)
        transition_output = write_st_file(self.output, name, sections)

        self.assertNotEqual(action_output, transition_output)
        self.assertIn("action body", action_output.read_text(encoding="utf-8"))
        self.assertIn("condition := TRUE;", transition_output.read_text(encoding="utf-8"))

    def test_empty_transition_is_written_as_its_own_file(self):
        self.write_object("", TRANSITION_TYPE_GUID, name="Ready")

        output = self.extract_file()

        self.assertTrue(output.is_file())
        self.assertEqual(
            output.read_text(encoding="utf-8"),
            "(* --- Implementation --- *)\n",
        )

    def test_qualified_filenames_work_for_extract_and_update_commands(self):
        def add_object(directory, name, number, text, parent=None):
            object_id = f"{number:08x}" + "0" * 24
            path = directory / f"{name.lower()}_{object_id[:8]}" / f"{object_id}.object"
            self.write_object(text, "(Guid)other", name, path, parent)
            return path

        application = add_object(self.root, "Application", 1, "")
        folder = application.parent / "control_logic_00000002"
        owner = add_object(folder, "Main_POU", 3, "run();\n", application)
        prop = add_object(owner.parent, "Ready", 4, "PROPERTY Ready : BOOL\n", owner)
        getter = add_object(prop.parent, "Get", 5, "Ready := FALSE;\n", prop)
        add_object(owner.parent, "Reset", 6, "reset();\n", owner)
        other_folder = application.parent / "backup_00000007"
        other = add_object(other_folder, "Main_POU", 8, "backup();\n", application)
        other_reset = add_object(other.parent, "Reset", 9, "reset_backup();\n", other)

        with patch.object(sys, "argv", ["extract_st", str(self.root), "-o", str(self.output)]):
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                extract_main()

        control = Path("application", "control_logic")
        backup = Path("application", "backup")
        self.assertEqual(
            {path.relative_to(self.output) for path in self.output.rglob("*.st")},
            {
                control / "Main_POU.st",
                control / "Main_POU.Reset.st",
                control / "Main_POU.Ready.st",
                control / "Main_POU.Ready.Get.st",
                backup / "Main_POU.st",
                backup / "Main_POU.Reset.st",
            },
        )
        (self.output / control / "Main_POU.Ready.Get.st").write_text(
            "(* --- Implementation --- *)\nReady := TRUE;\n", encoding="utf-8"
        )
        with patch.object(sys, "argv", ["update_st", str(self.root), "-i", str(self.output)]):
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors:
                update_main()

        self.assertEqual(errors.getvalue(), "update_st: updated 1 section(s)\n")
        self.assertEqual(self.object_text(getter), "(string)Ready := TRUE;\n")
        self.assertEqual(self.object_text(other_reset), "(string)reset_backup();\n")

    def test_extraction_rejects_colliding_qualified_names(self):
        for suffix in ("00000001", "00000002"):
            path = self.root / f"same_{suffix}" / f"{suffix}{'0' * 24}.object"
            self.write_object("value := 1;", "(Guid)other", "Same", path)

        with patch.object(sys, "argv", ["extract_st", str(self.root), "-o", str(self.output)]):
            with self.assertRaisesRegex(SystemExit, "duplicate object name: Same"):
                extract_main()
        self.assertEqual(list(self.output.rglob("*.st")), [])

if __name__ == "__main__":
    unittest.main()
