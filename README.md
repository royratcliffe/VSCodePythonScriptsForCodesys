# CODESYS VS Code Python Utilities

A collection of Python and PowerShell utilities for working with CODESYS
exported project objects and Structured Text in Git repositories.

## Features

- Extract declarations and implementations from CODESYS `.object` JSON files
  into `.st` source files.
- Update matching CODESYS project objects from extracted Structured Text.
- Watch a project directory and refresh extracted source when objects change.
- Keep staged `.object` JSON files consistently formatted.
- Dump CANopen remote-device SDO write lists in generated C/C++ style.
- Derive the project version from reachable Git release tags.
- Create GitHub releases from the version stored in the CODESYS project.
- Reformat all project objects with a PowerShell script.

## Requirements

- Python 3.9 or later
- Git
- GitHub CLI (`gh`) for release creation
- VS Code for the included task configuration
- CODESYS project objects exported beneath a `project` directory

Most Python scripts use only the standard library. The UDS and XCP clients
require the packages listed in `requirements.txt`; install them from the
project root with `python -m pip install -r .vscode\requirements.txt`. Use
Python 3.14 or 3.15 on Windows for the XCP dependencies.

## Project layout

By default, the scripts expect this layout:

```text
project/             CODESYS .object files
st/                  Extracted .st files
.vscode/             VS Code configuration and utility scripts
```

You can override the project and output directories on commands that support
those arguments.

## Usage

Run commands from the repository root.

For use with a CODESYS project, place this repository's contents in the
project's `.vscode` directory. The examples below use that deployment layout.

### Extract Structured Text

```powershell
python .vscode\extract_st.py
python .vscode\extract_st.py path\to\project --output-dir path\to\st
```

Add `--stdout` to print extracted source without writing `.st` files.
The project folder hierarchy is preserved without the GUID suffixes. A POU
named `A` produces `folder\A.st`, its member `B` produces `folder\A.B.st`, and
a property accessor can produce `folder\A.Property.Get.st`.
Action and transition objects are written to separate files. Actions use the
usual `Implementation` section header, and the update script reads the
action body verbatim.

For PLCopen XML exports, `plcopen2st.py` extracts POUs from both standard and
CODESYS layouts, including programmes. It writes ST members (including actions,
transitions, methods and properties) as `<POU>.<member>.st`. Property accessors
use `<POU>.<property>.Get.st` and `<POU>.<property>.Set.st`. Action files contain
only the ST body. Other exported member declarations are preserved where
present. Non-ST member bodies are skipped with a warning, and output-name
collisions involving POUs or their members are reported as errors:

```powershell
python .vscode\plcopen2st.py templateProject\HelloWorld.xml build\st
```

### Update project objects

```powershell
python .vscode\update_st.py --dry-run
python .vscode\update_st.py
```

The update script matches the same qualified paths and validates section labels
before writing changes. Older hyphenated filenames are not matched. To carry
existing edits forward, extract into a fresh directory and copy the edits into
the corresponding qualified files before running the update.

### Watch for changes

```powershell
python .vscode\watch_extract_st.py
python .vscode\watch_extract_st.py project --output-dir st --poll-interval 0.5 --debounce 1
```

Press `Ctrl+C` to stop the watcher.

### Format project objects

Format every valid JSON object beneath `project`:

```powershell
.\.vscode\Format-ObjectFiles.ps1 -Path project
```

Preview changes with:

```powershell
.\.vscode\Format-ObjectFiles.ps1 -Path project -WhatIf
```

### Format staged objects before commits

The `pre-commit` script formats staged `.object` files and restages them. Enable
it for a project using this deployment layout with:

```powershell
git config core.hooksPath .vscode
```

The hook file must use LF line endings. The `.gitattributes` configuration
enforces LF for repository text files. If Python is unavailable, the hook skips
object formatting.

### Update the project version

The release version is read from the nearest reachable release tag on the
current `HEAD` first-parent history. Supported tags use:

```text
vMajor.Minor.Patch
vMajor.Minor.Patch.Build
```

The unprefixed forms are also accepted.

```powershell
python .vscode\update_version.py --dry-run
python .vscode\update_version.py
```

The script requires full history and a reachable release tag. It writes the
derived `Major.Minor.Patch.Build` value to the CODESYS `Project Information`
object.

### Create a GitHub release

Authenticate GitHub CLI before using this command:

```powershell
gh auth login
```

Preview the release command without publishing or requiring a clean checkout:

```powershell
python .vscode\create_release.py --dry-run
```

Create the release:

```powershell
python .vscode\create_release.py
```

The checkout must be clean, the project information file must be tracked, and
the release tag must not already point to a different commit.

## VS Code tasks

The included `tasks.json` contains tasks for extraction, updates, formatting,
version updates, release creation, test execution, and hook installation. The
tasks expect the utility scripts to remain in `.vscode`.

### Run CannyIEC project tests

**Test with CODESYS (simulation)** runs `tests\codesys\run.ps1` from the
CannyIEC workspace. It requires PowerShell 7 and CODESYS V3.5 SP22 Patch 6.
Set `CODESYS_EXE` and `CODESYS_INSTANCE_PATH` if the installation is not in the
default location.

### Export PLCopen XML

Run the `export_plcopen` build task to export a CODESYS project or library
without opening the CODESYS UI. The task prompts for the input and output
paths. Leave either prompt blank to use the workspace folder name: the input
defaults to `<workspace name>.library` in the parent directory, and the output
defaults to `<workspace name>.xml` in the workspace. If that library does not
exist, the task uses `<workspace name>.project` in the parent directory when
present. The task uses the CODESYS V3.5 SP22 Patch 6 profile; set `CODESYS_EXE`
if the CODESYS executable is not detected automatically.

### Read and write UDS Data Identifiers

The `run uds_client` and `uds_client: write D001` tasks pass CAN settings
directly to Python without shell interpretation. The write task accepts
hexadecimal bytes with or without spaces, for example `01 02` or `0102`.
The client reads the identifiers given
with `--did`. Without `--did`, it reads the write targets if any were supplied,
or the default DID list otherwise. If the ECU rejects a write or the
Diagnostic Trouble Code (DTC) request, the client reports the error and
exits with a non-zero status after attempting the remaining operations.

### Read XCP measurements

Use a bench ECU and an A2L that matches its firmware. Pass one or more exact
`MEASUREMENT` names. The client resolves every name before opening the CAN
bus, then reads each scalar once in the requested order. Output is
`name = value`. Values use the A2L datatype, byte order and bit mask, but
aren't converted to engineering units. The client does not write calibration
values or configure DAQ.

#### VS Code task and command line

The **XCP: Read measurement (wavesharehat can0)** task prompts for one
measurement and connects to `can0` via `socketcand` at `wavesharehat:29536`.
The daemon must already be running on that host with `can0` configured and up.
The task uses the workspace's `.venv` directly. To set it up on Windows, run:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .vscode\requirements.txt
```

For a local PCAN adapter, run from the workspace root:

```powershell
.\.venv\Scripts\python.exe .vscode\xcp_client.py --interface pcan --channel PCAN_USBBUS1 CanIf_Prv_InitStatus_b time_us_u64
```

| Option | Purpose |
| --- | --- |
| `--a2l PATH` | Select an A2L explicitly. Otherwise, exactly one `<workspace name>_*_Application_merge.a2l` must exist in the workspace or its parent. |
| `--interface`, `--channel` | Select the python-can back end and its channel. Both are required. |
| `--bitrate` | Default: `1000000` bit/s. With `socketcand`, configure the physical CAN bitrate on the remote host; this option does not change it. |
| `--master-id`, `--slave-id` | Request and response CAN IDs. Defaults: `2045` (`0x7FD`) and `2046` (`0x7FE`). Decimal and hexadecimal values are accepted. |
| `--extended-id` | Use 29-bit CAN IDs instead of the default 11-bit IDs. |
| `--timeout` | XCP response timeout in seconds. Default: `1`; this is not the socketcand connection timeout. |
| `--can-config-context` | Select named python-can settings. The task uses `WAVESHAREHAT` and supplies the host and port via `CAN_CONFIG_WAVESHAREHAT`. |

#### Reading and troubleshooting

- **Measurement not found or ambiguous:** Check the exact, case-sensitive
  `MEASUREMENT` name and the selected A2L. A name found in more than one
  module cannot be resolved by this client.
- **Missing `ECU_ADDRESS`:** The entry describes a measurement but gives no
  address to read. Use an A2L that includes the address for the matching ECU
  firmware. Arrays, virtual measurements and indirect addresses are not
  supported.
- **A2L parser error:** Check the indicated line and the preceding block.
  An error at the next `/begin MEASUREMENT` can mean the previous block is
  missing `/end MEASUREMENT`.
- **XCP timeout:** Check the adapter or daemon, the CAN channel and bitrate,
  and the request and response IDs. The ECU must use byte address granularity.
  A value that does not fit in one XCP response requires the ECU to support
  slave block mode.

### Dump CANopen SDO writes

Pass one or more CODESYS CANopen `.object` files to print their `SDO List`
entries in download order:

```powershell
python .vscode\dump_sdo_writes.py path\to\device.object
```

## Tests

Run the unit tests with:

```powershell
python -m unittest discover -v -s .vscode
```
