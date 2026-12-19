"""Import the easyConfig PLCopen XML files using CODESYS IronPython 2.7."""

from __future__ import print_function

import os
import json
import xml.etree.ElementTree as ET
from datetime import datetime

from scriptengine import ConflictResolve, ImportReporter, projects


XML_FILES = (
    "bds_rts_ec.xml",
    "dsm_easyConfig.xml",
    "linCanSignals_easyConfig.xml",
)


class Reporter(ImportReporter):
    """Make incomplete imports fail rather than save a partial library."""

    def __init__(self):
        self.errors = []

    @property
    def aborting(self):
        return bool(self.errors)

    def error(self, message):
        self.errors.append(message)
        print("[ERROR] %s" % message)

    def warning(self, message):
        print("[WARNING] %s" % message)

    def resolve_conflict(self, obj):
        print("[INFO] Overwriting duplicate object: %s" % obj.get_name())
        return ConflictResolve.Replace

    def added(self, obj):
        pass

    def replaced(self, obj):
        print("[INFO] Replaced object: %s" % obj.get_name())

    def skipped(self, objectname):
        self.error("Skipped object: %s" % objectname)


def library_version(source):
    """Encode the BDS XML creation time as year.MMDD.HHMM.seconds."""
    header = ET.parse(source).getroot().find(
        "{http://www.plcopen.org/xml/tc6_0200}fileHeader"
    )
    if header is None or not header.get("creationDateTime"):
        raise ValueError("Missing fileHeader creationDateTime in %s" % source)
    timestamp = header.get("creationDateTime")
    date_format = "%Y-%m-%dT%H:%M:%S"
    if "." in timestamp:
        date_format += ".%f"
    created = datetime.strptime(timestamp, date_format)
    return (
        created.year,
        created.month * 100 + created.day,
        created.hour * 100 + created.minute,
        created.second,
    )


def project_name(workspace):
    """Read the easyConfig project name from project metadata."""
    metadata = os.path.join(
        workspace,
        "easyConfig",
        "easyConfig_ConfigData",
        "PROJECT_METADATA.json",
    )
    with open(metadata, "r") as file:
        name = json.load(file).get("name")
    if not name:
        raise ValueError("Missing project name in %s" % metadata)
    return name


def install_library(path):
    """Install a saved library in the CODESYS library repository."""
    if not librarymanager.repositories:
        raise RuntimeError("CODESYS has no library repositories.")
    repository = librarymanager.repositories[0]
    librarymanager.install_library(path, repository, True)
    print("[INFO] Installed %s" % path)


def main():
    workspace = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    directory = os.path.join(
        workspace,
        "BODAS-RTS",
        "CodesysImports",
        "easyConfig",
    )
    library_name = "%s_easyConfig" % project_name(workspace)
    output = os.path.join(
        os.path.dirname(directory),
        "%s.library" % library_name,
    )
    sources = [os.path.join(directory, name) for name in XML_FILES]

    for source in sources:
        if not os.path.isfile(source):
            raise IOError("Missing PLCopen XML file: %s" % source)
    print("[INFO] All required PLCopen XML files are present.")
    # Overwrite the output if it already exists.
    if os.path.exists(output):
        print("[INFO] Overwriting existing output: %s" % output)
        os.remove(output)
    if projects.primary is not None:
        raise RuntimeError("Close the current CODESYS project before running this script.")
    version = library_version(os.path.join(directory, "bds_rts_ec.xml"))
    print("[INFO] Library version: %s" % ".".join(str(part) for part in version))

    # PLCopen XML import requires a primary project in CODESYS.
    project = projects.create(output, True)
    try:
        for source in sources:
            print("[INFO] Importing %s" % source)
            reporter = Reporter()
            project.import_xml(reporter, source, True)
            if reporter.errors:
                raise RuntimeError(
                    "PLCopen XML import failed for %s:\n%s"
                    % (source, "\n".join(reporter.errors))
                )

        info = project.get_project_info()
        info.company = "BODAS"
        info.title = library_name
        info.version = version
        info.default_namespace = "easyConfig"
        project.save()

        if not os.path.isfile(output) or os.path.getsize(output) == 0:
            raise IOError("CODESYS did not save a non-empty library: %s" % output)
        install_library(output)
    finally:
        project.close()

    if not os.path.isfile(output) or os.path.getsize(output) == 0:
        raise IOError("CODESYS did not save a non-empty library: %s" % output)
    print("[INFO] Created %s" % output)


if __name__ == "__main__":
    main()
