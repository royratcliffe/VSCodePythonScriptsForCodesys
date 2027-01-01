"""Export a CODESYS project to PLCopen XML without opening the CODESYS UI."""

import argparse
import base64
import os
import subprocess
import sys
from pathlib import Path


DEFAULT_PROFILE = "CODESYS V3.5 SP22 Patch 6"


def find_codesys_executable(explicit=None):
    if explicit:
        executable = Path(explicit).expanduser()
        if executable.is_file():
            return str(executable.resolve())
        raise FileNotFoundError("CODESYS executable not found: " + str(executable))

    environment_executable = os.environ.get("CODESYS_EXE")
    if environment_executable:
        executable = Path(environment_executable).expanduser()
        if executable.is_file():
            return str(executable.resolve())

    candidates = [
        Path(r"C:\Program Files\CODESYS 3.5.22.60\CODESYS\Common\CODESYS.exe"),
        Path(r"C:\Program Files\CODESYS 3.5.22.0\CODESYS\Common\CODESYS.exe"),
        Path(r"C:\Program Files (x86)\CODESYS 3.5.22.0\CODESYS\Common\CODESYS.exe"),
    ]

    for roots in (
        Path(r"C:\Program Files"),
        Path(r"C:\Program Files (x86)"),
    ):
        if roots.is_dir():
            candidates.extend(roots.glob(r"CODESYS*\CODESYS\Common\CODESYS.exe"))

    for candidate in sorted(set(candidates), key=str, reverse=True):
        if candidate.is_file():
            return str(candidate.resolve())
    return None


def quote_command_value(value):
    """Quote a CODESYS command-line value for Windows.

    Reject embedded quotes and line breaks. Double trailing backslashes so
    they do not escape the closing quote.

    Raises:
        ValueError: If the value contains a quote or line break.
    """
    value = str(value)
    if any(character in value for character in '"\r\n'):
        raise ValueError("CODESYS command values cannot contain quotes or line breaks.")
    without_trailing_slashes = value.rstrip("\\")
    trailing_slashes = len(value) - len(without_trailing_slashes)
    return '"' + without_trailing_slashes + "\\" * (trailing_slashes * 2) + '"'


def build_command(codesys, profile, export_script, project, output):
    # CODESYS splits script arguments separately from the Windows command line.
    script_args = [
        base64.b64encode(str(path).encode("utf-8")).decode("ascii")
        for path in (project, output)
    ]
    return " ".join(
        [
            quote_command_value(codesys),
            "--noUI",
            "--profile=" + quote_command_value(profile),
            "--runscript=" + quote_command_value(export_script),
            "--scriptargs:'" + " ".join(script_args) + "'",
        ]
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--profile", default=DEFAULT_PROFILE)
    parser.add_argument(
        "--codesys-exe",
        help="CODESYS executable path (or set CODESYS_EXE)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show resolved paths and the CODESYS command",
    )
    args = parser.parse_args()

    workspace = Path.cwd()
    # Determine the default project files based on the workspace name.
    # Look for a default in the workspace parent directory. Project
    # files are checked in order, and the first existing file is used.
    default_projects = (
        workspace.parent / f"{workspace.name}.library",
        workspace.parent / f"{workspace.name}.project",
    )
    project = Path(args.project) if args.project else next(
        (candidate for candidate in default_projects if candidate.is_file()),
        default_projects[0],
    )
    output = Path(args.output or workspace / f"{workspace.name}.xml")
    project = project.expanduser().resolve()
    output = output.expanduser().resolve()
    export_script = Path(__file__).resolve().with_name("export_plcopen_codesys.py")

    try:
        codesys = find_codesys_executable(args.codesys_exe)
    except FileNotFoundError as error:
        print(str(error), file=sys.stderr)
        return 1

    if codesys is None:
        print("CODESYS executable not found.", file=sys.stderr)
        print("Set CODESYS_EXE or pass --codesys-exe.", file=sys.stderr)
        return 1
    if not project.is_file():
        print("CODESYS project not found: " + str(project), file=sys.stderr)
        return 1
    if not export_script.is_file():
        print("CODESYS export script not found: " + str(export_script), file=sys.stderr)
        return 1

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        command = build_command(
            codesys=codesys,
            profile=args.profile,
            export_script=export_script,
            project=project,
            output=output,
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1

    if args.verbose:
        print("CODESYS executable: " + str(codesys))
        print("CODESYS profile: " + args.profile)
        print("Export script: " + str(export_script))
        print("Project: " + str(project))
        print("Output: " + str(output))
        print("Command: " + command)

    print("Exporting " + subprocess.list2cmdline([str(project)]) + "...")
    print("Output: " + subprocess.list2cmdline([str(output)]))
    completed = subprocess.run(command, executable=codesys, check=False)
    if completed.returncode != 0:
        print(
            "CODESYS export failed with exit code "
            + str(completed.returncode)
            + ".",
            file=sys.stderr,
        )
        return completed.returncode
    if not output.is_file() or output.stat().st_size == 0:
        print("CODESYS reported success, but the output was not created: " + str(output), file=sys.stderr)
        return 1

    print("PLCopen export complete: " + str(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
