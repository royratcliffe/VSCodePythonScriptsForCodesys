"""CODESYS IronPython script that exports an open project to PLCopen XML."""

import base64
import sys

if len(sys.argv) != 3:
    system.write_message(
        Severity.Error,
        "Expected two base64-encoded UTF-8 paths in --scriptargs",
    )
    raise Exception("Invalid export arguments")

project_path = base64.b64decode(sys.argv[1]).decode("utf-8")
export_path = base64.b64decode(sys.argv[2]).decode("utf-8")
if not project_path or not export_path:
    raise ValueError("Project and export paths must not be empty")


class Reporter(ExportReporter):
    def error(self, obj, msg):
        system.write_message(Severity.Error, "Export error %s: %s" % (obj, msg))

    def warning(self, obj, msg):
        system.write_message(Severity.Warning, "Export warning %s: %s" % (obj, msg))

    def nonexportable(self, obj):
        system.write_message(Severity.Information, "Non-exportable: %s" % obj)

    @property
    def aborting(self):
        return False


project = None

try:
    project = projects.open(project_path)
    reporter = Reporter()
    # Export declarations as plaintext rather than structured XML elements.
    project.export_xml(
        reporter,
        project.get_children(recursive=True),
        export_path,
        recursive=True,
        declarations_as_plaintext=True,
    )
except Exception as error:
    system.write_message(Severity.Error, "Export failed: " + str(error))
    if project is not None:
        project.close()
    raise
else:
    if project is not None:
        project.close()
    system.write_message(Severity.Information, "Export done: " + export_path)
