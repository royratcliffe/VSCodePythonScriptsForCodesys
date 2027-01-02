#!/usr/bin/env python3
"""Insert missing /end MEASUREMENT markers into an A2L file.

Usage: python .vscode\\fix_a2l_measurements.py input.a2l output.a2l

An existing output file is overwritten; the input and output must be different
files. The script only repairs missing measurement ends; it does not validate
measurement fields or other A2L syntax.
"""

import argparse
import re
import sys
from pathlib import Path


# Consume strings and comments before directives so their contents are ignored.
# The unterminated alternatives prevent scanning past malformed input.
TOKENS = re.compile(
    rb'"(?:\\[\s\S]|[^"\\])*"|(?P<bad_string>"(?:\\[\s\S]|[^"\\])*\Z)'
    rb"|/\*[\s\S]*?\*/|(?P<bad_comment>/\*[\s\S]*\Z)|//[^\r\n]*"
    rb"|/(begin|end)\s+([A-Za-z_][A-Za-z_0-9]*)"
)
# Block-valued keywords permitted directly inside a MEASUREMENT.
MEASUREMENT_CHILDREN = {
    b"ANNOTATION",
    b"BIT_OPERATION",
    b"FUNCTION_LIST",
    b"IF_DATA",
    b"VIRTUAL",
}


def repair(data: bytes) -> tuple[bytes, int]:
    """Return the repaired bytes and the number of inserted markers."""
    stack = []
    insertions = []

    def insert_end(position: int) -> None:
        line_start = data.rfind(b"\n", 0, position) + 1
        indent = data[line_start:position]
        # Preserve indentation for line-start directives; separate inline tokens.
        if indent.strip(b" \t\r"):
            marker = b"/end MEASUREMENT "
        else:
            newline = b"\r\n" if b"\r\n" in data else b"\n"
            marker = b"/end MEASUREMENT" + newline + indent
        insertions.append((position, marker))
        stack.pop()

    for token in TOKENS.finditer(data):
        if token.group("bad_string"):
            raise ValueError("Unterminated quoted string")
        if token.group("bad_comment"):
            raise ValueError("Unterminated block comment")
        action, name = token.group(3), token.group(4)
        if action is None:
            continue
        if action == b"begin":
            # A new non-child block marks the end of an open measurement.
            if stack and stack[-1] == b"MEASUREMENT" and name not in MEASUREMENT_CHILDREN:
                insert_end(token.start())
            stack.append(name)
        else:
            # Close the measurement before checking the enclosing block's end.
            if stack and stack[-1] == b"MEASUREMENT" and name != b"MEASUREMENT":
                insert_end(token.start())
            if not stack or stack[-1] != name:
                raise ValueError(f"Unmatched /end {name.decode('ascii')}")
            stack.pop()

    if stack and stack[-1] == b"MEASUREMENT":
        if data and not data.endswith((b"\n", b"\r")):
            newline = b"\r\n" if b"\r\n" in data else b"\n"
            insertions.append((len(data), newline + b"/end MEASUREMENT" + newline))
            stack.pop()
        else:
            insert_end(len(data))
    if stack:
        raise ValueError(f"Unclosed /begin {stack[-1].decode('ascii')}")

    # Insert from the end to keep the recorded byte offsets valid.
    for position, marker in reversed(insertions):
        data = data[:position] + marker + data[position:]
    return data, len(insertions)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Original A2L file")
    parser.add_argument("output", type=Path, help="Repaired A2L file (overwritten if it exists)")
    args = parser.parse_args()
    try:
        repaired, count = repair(args.input.read_bytes())
        if args.output.exists() and args.input.samefile(args.output):
            raise ValueError("Input and output must be different files")
        with args.output.open("wb") as output:
            output.write(repaired)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Inserted {count} missing /end MEASUREMENT marker(s) into {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
