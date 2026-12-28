r"""Convert a CODESYS PLCopen XML export to IEC 61131-3 Structured Text files.

Writes one UTF-8 ``<name>.st`` file per data type or program organisation
unit (POU). It uses the exported CODESYS ``InterfaceAsPlainText`` declaration
rather than reconstructing it from XML. For POUs, it appends the ``<ST>`` body
and the closing keyword for the POU type.

Data types and POUs are looked up separately. For each kind, the converter
prefers the standard PLCopen ``<types>`` entries and falls back to CODESYS
``<addData>`` entries only when the standard entries are absent or empty.

Usage: python .vscode\plcopen2st.py [input.xml] [output_dir]
Example: python .vscode\plcopen2st.py templateProject\HelloWorld.xml

Defaults to ``<working directory name>.xml`` and ``build/st``.
"""

import sys
from pathlib import Path
import xml.etree.ElementTree as ET

NS = {"p": "http://www.plcopen.org/xml/tc6_0200", "x": "http://www.w3.org/1999/xhtml"}
PLAINTEXT = "http://www.3s-software.com/plcopenxml/interfaceasplaintext"
DATATYPE = "http://www.3s-software.com/plcopenxml/datatype"
POU = "http://www.3s-software.com/plcopenxml/pou"


def text_of(elem, path):
    """Return the matching element's direct text, or an empty string."""
    node = elem.find(path, NS)
    return (node.text or "") if node is not None else ""


def declaration(elem):
    """Read the declaration as exported by the CODESYS text editor."""
    return text_of(elem, f"p:addData/p:data[@name='{PLAINTEXT}']/p:InterfaceAsPlainText/x:xhtml")


def pou_end(pou_type):
    """Return the POU closing keyword, defaulting to ``END_PROGRAM``."""
    return {"function": "END_FUNCTION", "functionBlock": "END_FUNCTION_BLOCK"}.get(pou_type, "END_PROGRAM")


def elements(root, plcopen_path, codesys_path):
    """Return matches from the standard layout or its CODESYS fallback."""
    # Full project exports (such as HelloWorld) can have empty <types> sections.
    matches = list(root.iterfind(plcopen_path, NS))
    return matches if matches else root.iterfind(codesys_path, NS)


def convert(xml_path, out_dir):
    """Convert the export into ``out_dir`` and return the number of writes.

    The output directory is created if needed. Existing files of the same
    names are overwritten; other files are left untouched.
    """
    root = ET.parse(xml_path).getroot()
    out_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    data_types = elements(
        root,
        ".//p:types/p:dataTypes/p:dataType",
        f".//p:data[@name='{DATATYPE}']/p:dataType",
    )
    for dt in data_types:
        (out_dir / f"{dt.get('name')}.st").write_text(declaration(dt).rstrip() + "\n", encoding="utf-8")
        count += 1
    pous = elements(
        root,
        ".//p:types/p:pous/p:pou",
        f".//p:data[@name='{POU}']/p:pou",
    )
    for pou in pous:
        body = text_of(pou, "p:body/p:ST/x:xhtml")
        text = f"{declaration(pou).rstrip()}\n\n{body.rstrip()}\n{pou_end(pou.get('pouType'))}\n"
        (out_dir / f"{pou.get('name')}.st").write_text(text, encoding="utf-8")
        count += 1
    return count


if __name__ == "__main__":
    src = Path(sys.argv[1] if len(sys.argv) > 1 else f"{Path.cwd().name}.xml")
    dst = Path(sys.argv[2] if len(sys.argv) > 2 else "build/st")
    print(f"Wrote {convert(src, dst)} files to {dst}")
