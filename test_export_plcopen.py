import base64
import json
import runpy
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from export_plcopen import build_command, main


class CommandLineTests(unittest.TestCase):
    def test_quotes_values_without_quoting_option_names(self):
        command = build_command(
            r"C:\Program Files\CODESYS.exe",
            "CODESYS V3.5 SP22 Patch 6",
            r"D:\folder with spaces\export.py",
            r"D:\folder with spaces\project.library",
            r"D:\folder with spaces\output.xml",
        )
        self.assertEqual(
            command,
            '"C:\\Program Files\\CODESYS.exe" --noUI '
            '--profile="CODESYS V3.5 SP22 Patch 6" '
            '--runscript="D:\\folder with spaces\\export.py" '
            "--scriptargs:'"
            + base64.b64encode(r"D:\folder with spaces\project.library".encode()).decode()
            + " "
            + base64.b64encode(r"D:\folder with spaces\output.xml".encode()).decode()
            + "'",
        )

    def test_windows_process_receives_intact_arguments(self):
        command = build_command(
            sys.executable,
            "CODESYS V3.5 SP22 Patch 6",
            r"D:\folder with spaces\export.py",
            r"D:\folder with spaces\project.library",
            r"D:\folder with spaces\output.xml",
        )
        arguments = command[command.index(" --noUI"):]
        python = subprocess.list2cmdline([sys.executable])
        code = "import json,sys;print(json.dumps(sys.argv[1:]))"
        result = subprocess.run(
            python + ' -c "' + code + '"' + arguments,
            executable=sys.executable,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(
            json.loads(result.stdout)[:3],
            [
                "--noUI",
                "--profile=CODESYS V3.5 SP22 Patch 6",
                r"--runscript=D:\folder with spaces\export.py",
            ],
        )

    def test_rejects_embedded_quotes(self):
        with self.assertRaises(ValueError):
            build_command("codesys.exe", 'invalid"profile', "export.py", "a", "b")


class ExportTests(unittest.TestCase):
    @patch("export_plcopen.subprocess.run")
    def test_cli_runs_the_bundled_export_script(self, run):
        with TemporaryDirectory() as directory:
            project = Path(directory) / "example.library"
            output = project.with_suffix(".xml")
            project.touch()
            argv = [
                "export_plcopen.py",
                "--project", str(project),
                "--output", str(output),
                "--codesys-exe", sys.executable,
            ]

            def export(command, **kwargs):
                output.write_text("<project />", encoding="utf-8")
                return subprocess.CompletedProcess(command, 0)

            run.side_effect = export
            with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
                self.assertEqual(main(), 0)
            script = Path(__file__).resolve().with_name("export_plcopen_codesys.py")
            self.assertIn(f'--runscript="{script}"', run.call_args.args[0])

    @patch("export_plcopen.subprocess.run")
    @patch("export_plcopen.build_command", wraps=build_command)
    def test_blank_paths_use_workspace_name(self, command, run):
        with TemporaryDirectory() as directory:
            workspace = Path(directory).resolve() / "Example workspace.v2"
            workspace.mkdir()
            project = workspace.parent / "Example workspace.v2.library"
            project_file = workspace.parent / "Example workspace.v2.project"
            output = workspace / "Example workspace.v2.xml"
            project.touch()
            project_file.touch()
            argv = [
                "export_plcopen.py",
                "--project", "",
                "--output", "",
                "--codesys-exe", sys.executable,
            ]

            def export(command_line, **kwargs):
                output.write_text("<project />", encoding="utf-8")
                return subprocess.CompletedProcess(command_line, 0)

            run.side_effect = export
            with patch.object(Path, "cwd", return_value=workspace):
                with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
                    self.assertEqual(main(), 0)
            self.assertEqual(command.call_args.kwargs["project"], project)
            self.assertEqual(command.call_args.kwargs["output"], output)

    @patch("export_plcopen.subprocess.run")
    @patch("export_plcopen.build_command", wraps=build_command)
    def test_blank_project_falls_back_to_existing_project_file(self, command, run):
        with TemporaryDirectory() as directory:
            workspace = Path(directory).resolve() / "Example workspace.v2"
            workspace.mkdir()
            project = workspace.parent / "Example workspace.v2.project"
            output = workspace / "Example workspace.v2.xml"
            project.touch()
            argv = [
                "export_plcopen.py",
                "--project", "",
                "--output", "",
                "--codesys-exe", sys.executable,
            ]

            def export(command_line, **kwargs):
                output.write_text("<project />", encoding="utf-8")
                return subprocess.CompletedProcess(command_line, 0)

            run.side_effect = export
            with patch.object(Path, "cwd", return_value=workspace):
                with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
                    self.assertEqual(main(), 0)
            self.assertEqual(command.call_args.kwargs["project"], project)


class CodesysScriptTests(unittest.TestCase):
    def test_decodes_script_arguments_before_export(self):
        project_path = "D:\\library folder\\test_\N{LATIN SMALL LETTER E WITH ACUTE}.library"
        output_path = "D:\\output folder\\test.xml"
        encoded = [
            base64.b64encode(path.encode("utf-8")).decode("ascii")
            for path in (project_path, output_path)
        ]
        project = Mock()
        projects = Mock()
        projects.open.return_value = project
        system = Mock()
        severity = Mock()
        script = Path(__file__).with_name("export_plcopen_codesys.py")
        with patch.object(sys, "argv", [str(script), *encoded]):
            runpy.run_path(
                str(script),
                init_globals={
                    "ExportReporter": object,
                    "projects": projects,
                    "system": system,
                    "Severity": severity,
                },
            )
        projects.open.assert_called_once_with(project_path)
        self.assertEqual(project.export_xml.call_args.args[2], output_path)
        project.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
