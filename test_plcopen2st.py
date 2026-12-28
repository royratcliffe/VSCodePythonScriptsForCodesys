import tempfile
import unittest
from pathlib import Path

from plcopen2st import convert


PLCOPEN = "http://www.plcopen.org/xml/tc6_0200"
XHTML = "http://www.w3.org/1999/xhtml"
PLAINTEXT = "http://www.3s-software.com/plcopenxml/interfaceasplaintext"


class ConvertTests(unittest.TestCase):
    def convert_xml(self, xml):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        source = root / "input.xml"
        output = root / "st"
        source.write_text(xml, encoding="utf-8")
        return convert(source, output), output

    def test_converts_standard_plcopen_layout(self):
        count, output = self.convert_xml(
            f"""<project xmlns="{PLCOPEN}" xmlns:x="{XHTML}">
                <types><dataTypes><dataType name="Flag">
                    <addData><data name="{PLAINTEXT}"><InterfaceAsPlainText>
                        <x:xhtml>TYPE Flag : BOOL; END_TYPE</x:xhtml>
                    </InterfaceAsPlainText></data></addData>
                </dataType></dataTypes><pous /></types>
            </project>"""
        )

        self.assertEqual(count, 1)
        self.assertEqual(
            (output / "Flag.st").read_text(encoding="utf-8"),
            "TYPE Flag : BOOL; END_TYPE\n",
        )

    def test_converts_codesys_embedded_layout(self):
        count, output = self.convert_xml(
            f"""<project xmlns="{PLCOPEN}" xmlns:x="{XHTML}">
                <types><dataTypes /><pous /></types>
                <instances><configurations><configuration><resource><addData>
                    <data name="http://www.3s-software.com/plcopenxml/datatype">
                        <dataType name="Flag">
                            <addData><data name="{PLAINTEXT}"><InterfaceAsPlainText>
                                <x:xhtml>TYPE Flag : BOOL; END_TYPE</x:xhtml>
                            </InterfaceAsPlainText></data></addData>
                        </dataType>
                    </data>
                    <data name="http://www.3s-software.com/plcopenxml/pou">
                        <pou name="MAIN" pouType="program">
                            <body><ST><x:xhtml>Flag := TRUE;</x:xhtml></ST></body>
                            <addData><data name="{PLAINTEXT}"><InterfaceAsPlainText>
                                <x:xhtml>PROGRAM MAIN</x:xhtml>
                            </InterfaceAsPlainText></data></addData>
                        </pou>
                    </data>
                </addData></resource></configuration></configurations></instances>
            </project>"""
        )

        self.assertEqual(count, 2)
        self.assertEqual(
            (output / "Flag.st").read_text(encoding="utf-8"),
            "TYPE Flag : BOOL; END_TYPE\n",
        )
        self.assertEqual(
            (output / "MAIN.st").read_text(encoding="utf-8"),
            "PROGRAM MAIN\n\nFlag := TRUE;\nEND_PROGRAM\n",
        )


if __name__ == "__main__":
    unittest.main()
