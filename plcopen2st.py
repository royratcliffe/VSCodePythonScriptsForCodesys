r"""Convert a CODESYS PLCopen XML export to IEC 61131-3 Structured Text files.

Writes one UTF-8 ``<name>.st`` file per data type or program organisation
unit (POU). It uses the exported CODESYS ``InterfaceAsPlainText`` declaration
rather than reconstructing it from XML. For POUs, it appends the ``<ST>`` body
and the closing keyword for the POU type. ST members are written separately
as ``<POU>.<member>.st``, with property accessors under the qualified property name.

Data types use standard PLCopen ``<types>`` entries when present, otherwise
CODESYS ``<addData>`` entries. POUs are collected from both layouts.

Usage: python .vscode\plcopen2st.py [input.xml] [output_dir]
Example: python .vscode\plcopen2st.py templateProject\HelloWorld.xml

Defaults to ``<working directory name>.xml`` and ``build/st``.
"""

import sys
from itertools import chain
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


def member_source(member, parent_name, default_name=None):
    """Yield a member's source and the source of any property accessors."""
    body = member.find("p:body", NS)
    # If the member has no body, it might still have a signature.
    signature = text_of(member, "p:InterfaceAsPlainText/x:xhtml") or declaration(member)
    if body is None and not signature:
        return
    kind = member.tag.rsplit("}", 1)[-1].lower()
    name = member.get("name", default_name)
    st = body.find("p:ST/x:xhtml", NS) if body is not None else None
    if body is not None and st is None:
        print(f"plcopen2st: skipping non-ST {kind} {parent_name}.{name}", file=sys.stderr)
        return
    if not name or any(character in name for character in "\\/:"):
        raise ValueError(f"invalid {kind} name in {parent_name}: {name!r}")

    qualified = f"{parent_name}.{name}"
    text = (st.text or "").rstrip() if st is not None else ""
    # Prepend the signature to the ST body if it exists.
    if signature:
        text = f"{signature.rstrip()}\n\n{text}" if text else signature.rstrip()
    yield qualified, text + "\n"

    for accessor in member.iterfind("p:*", NS):
        tag = accessor.tag.rsplit("}", 1)[-1]
        if tag in ("GetAccessor", "SetAccessor"):
            yield from member_source(accessor, qualified, tag.removesuffix("Accessor"))


def member_sources(pou, pou_name):
    """Discover members in PLCopen groups and CODESYS addData entries."""
    for group in pou.iterfind("p:*", NS):
        tag = group.tag.rsplit("}", 1)[-1]
        if tag in ("interface", "body"):
            continue
        path = "p:data/p:*" if tag == "addData" else "p:*"
        for member in group.iterfind(path, NS):
            yield from member_source(member, pou_name)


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
    data_types = list(data_types)
    pous = list(
        chain(
            root.iterfind(".//p:types/p:pous/p:pou", NS),
            root.iterfind(f".//p:data[@name='{POU}']/p:pou", NS),
        )
    )
    names = {dt.get("name", "").casefold() for dt in data_types}
    members = []
    for pou in pous:
        name = pou.get("name")
        if not name:
            raise ValueError("POU has no name")
        if name.casefold() in names:
            raise ValueError(f"duplicate output name: {name}")
        names.add(name.casefold())
        for member_name, source in member_sources(pou, name):
            if member_name.casefold() in names:
                raise ValueError(f"duplicate output name: {member_name}")
            names.add(member_name.casefold())
            members.append((member_name, source))

    for dt in data_types:
        (out_dir / f"{dt.get('name')}.st").write_text(declaration(dt).rstrip() + "\n", encoding="utf-8")
        count += 1
    for pou in pous:
        body = text_of(pou, "p:body/p:ST/x:xhtml")
        text = f"{declaration(pou).rstrip()}\n\n{body.rstrip()}\n{pou_end(pou.get('pouType'))}\n"
        (out_dir / f"{pou.get('name')}.st").write_text(text, encoding="utf-8")
        count += 1
    for name, source in members:
        (out_dir / f"{name}.st").write_text(source, encoding="utf-8")
        count += 1
    return count


if __name__ == "__main__":
    src = Path(sys.argv[1] if len(sys.argv) > 1 else f"{Path.cwd().name}.xml")
    dst = Path(sys.argv[2] if len(sys.argv) > 2 else "plcopen/st")
    print(f"Wrote {convert(src, dst)} files to {dst}")
