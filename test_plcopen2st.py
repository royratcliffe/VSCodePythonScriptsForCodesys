import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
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

    def test_converts_pous_from_both_layouts(self):
        count, output = self.convert_xml(
            f"""<project xmlns="{PLCOPEN}" xmlns:x="{XHTML}">
                <types><pous>
                    <pou name="Compute" pouType="function">
                        <body><ST><x:xhtml>Compute := 1;</x:xhtml></ST></body>
                        <addData><data name="{PLAINTEXT}"><InterfaceAsPlainText>
                            <x:xhtml>FUNCTION Compute : INT</x:xhtml>
                        </InterfaceAsPlainText></data></addData>
                    </pou>
                </pous></types>
                <addData><data name="http://www.3s-software.com/plcopenxml/pou">
                    <pou name="MAIN" pouType="program">
                        <body><ST><x:xhtml>Compute();</x:xhtml></ST></body>
                        <addData><data name="{PLAINTEXT}"><InterfaceAsPlainText>
                            <x:xhtml>PROGRAM MAIN</x:xhtml>
                        </InterfaceAsPlainText></data></addData>
                    </pou>
                </data><data name="http://www.3s-software.com/plcopenxml/pou">
                    <pou name="Worker" pouType="functionBlock">
                        <body><ST><x:xhtml>value := 1;</x:xhtml></ST></body>
                        <addData><data name="{PLAINTEXT}"><InterfaceAsPlainText>
                            <x:xhtml>FUNCTION_BLOCK Worker</x:xhtml>
                        </InterfaceAsPlainText></data></addData>
                    </pou>
                </data></addData>
            </project>"""
        )
        self.assertEqual(count, 3)
        self.assertEqual(
            (output / "Compute.st").read_text(encoding="utf-8"),
            "FUNCTION Compute : INT\n\nCompute := 1;\nEND_FUNCTION\n",
        )
        self.assertEqual(
            (output / "MAIN.st").read_text(encoding="utf-8"),
            "PROGRAM MAIN\n\nCompute();\nEND_PROGRAM\n",
        )
        self.assertEqual(
            (output / "Worker.st").read_text(encoding="utf-8"),
            "FUNCTION_BLOCK Worker\n\nvalue := 1;\nEND_FUNCTION_BLOCK\n",
        )

    def test_rejects_duplicate_pou_output_names_before_writing(self):
        xml = f"""<project xmlns="{PLCOPEN}">
            <types><pous><pou name="MAIN" pouType="program" /></pous></types>
            <addData><data name="http://www.3s-software.com/plcopenxml/pou">
                <pou name="main" pouType="functionBlock" />
            </data></addData>
        </project>"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.xml"
            output = Path(directory) / "st"
            source.write_text(xml, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate output name: main"):
                convert(source, output)
            self.assertEqual(list(output.iterdir()), [])

    def test_extracts_st_actions_and_transitions_separately(self):
        errors = StringIO()
        with redirect_stderr(errors):
            count, output = self.convert_xml(
                f"""<project xmlns="{PLCOPEN}" xmlns:x="{XHTML}">
                <types><pous>
                    <pou name="MAIN" pouType="program">
                        <actions>
                            <action name="Initialise"><body><ST>
                                <x:xhtml>Flag := TRUE;</x:xhtml>
                            </ST></body></action>
                            <action name="Reset"><body><ST>
                                <x:xhtml>Flag := FALSE;</x:xhtml>
                            </ST></body></action>
                            <action name="OtherLanguage"><body><FBD /></body></action>
                        </actions>
                        <transitions>
                            <transition name="Ready"><body><ST>
                                <x:xhtml>Flag AND ReadyToStart</x:xhtml>
                            </ST></body></transition>
                            <transition name="OtherCondition"><body><LD /></body></transition>
                        </transitions>
                        <body><ST><x:xhtml>Initialise();</x:xhtml></ST></body>
                        <addData><data name="{PLAINTEXT}"><InterfaceAsPlainText>
                            <x:xhtml>PROGRAM MAIN</x:xhtml>
                        </InterfaceAsPlainText></data></addData>
                    </pou>
                </pous></types>
                <addData><data name="http://www.3s-software.com/plcopenxml/pou">
                    <pou name="Worker" pouType="functionBlock">
                        <actions>
                            <action name="Initialise"><body><ST>
                                <x:xhtml>Value := 1;</x:xhtml>
                            </ST></body></action>
                        </actions>
                        <transitions>
                            <transition name="Empty"><body><ST>
                                <x:xhtml />
                            </ST></body></transition>
                        </transitions>
                    </pou>
                </data></addData>
            </project>"""
            )

        self.assertEqual(count, 7)
        self.assertEqual(
            {path.name: path.read_text(encoding="utf-8") for path in output.iterdir()},
            {
                "MAIN.st": "PROGRAM MAIN\n\nInitialise();\nEND_PROGRAM\n",
                "MAIN.Initialise.st": "Flag := TRUE;\n",
                "MAIN.Reset.st": "Flag := FALSE;\n",
                "MAIN.Ready.st": "Flag AND ReadyToStart\n",
                "Worker.st": "\n\n\nEND_FUNCTION_BLOCK\n",
                "Worker.Initialise.st": "Value := 1;\n",
                "Worker.Empty.st": "\n",
            },
        )
        self.assertIn("skipping non-ST action MAIN.OtherLanguage", errors.getvalue())
        self.assertIn("skipping non-ST transition MAIN.OtherCondition", errors.getvalue())

    def test_discovers_extended_members_and_preserves_declarations(self):
        count, output = self.convert_xml(
            f"""<project xmlns="{PLCOPEN}" xmlns:x="{XHTML}">
                <types><pous><pou name="MAIN" pouType="program">
                    <interface><localVars>
                        <addData><data name="{PLAINTEXT}"><InterfaceAsPlainText>
                            <x:xhtml>VAR Flag : BOOL; END_VAR</x:xhtml>
                        </InterfaceAsPlainText></data></addData>
                    </localVars></interface>
                    <extensions><customMember name="Extra"><body><ST>
                        <x:xhtml>Flag := TRUE;</x:xhtml>
                    </ST></body></customMember></extensions>
                    <addData>
                        <data name="http://www.3s-software.com/plcopenxml/method">
                            <Method name="Reset">
                                <body><ST><x:xhtml>Flag := FALSE;</x:xhtml></ST></body>
                                <InterfaceAsPlainText><x:xhtml>METHOD Reset</x:xhtml></InterfaceAsPlainText>
                            </Method>
                        </data>
                        <data name="http://www.3s-software.com/plcopenxml/property">
                            <Property name="Ready">
                                <InterfaceAsPlainText><x:xhtml>PROPERTY Ready : BOOL</x:xhtml></InterfaceAsPlainText>
                                <GetAccessor><body><ST><x:xhtml>Ready := Flag;</x:xhtml></ST></body></GetAccessor>
                                <SetAccessor><body><ST><x:xhtml /></ST></body></SetAccessor>
                            </Property>
                        </data>
                    </addData>
                </pou></pous></types>
            </project>"""
        )
        self.assertEqual(count, 6)
        self.assertEqual(
            {path.name: path.read_text(encoding="utf-8") for path in output.iterdir()},
            {
                "MAIN.st": "\n\n\nEND_PROGRAM\n",
                "MAIN.Extra.st": "Flag := TRUE;\n",
                "MAIN.Reset.st": "METHOD Reset\n\nFlag := FALSE;\n",
                "MAIN.Ready.st": "PROPERTY Ready : BOOL\n",
                "MAIN.Ready.Get.st": "Ready := Flag;\n",
                "MAIN.Ready.Set.st": "\n",
            },
        )

    def test_rejects_duplicate_member_output_names_before_writing(self):
        xml = f"""<project xmlns="{PLCOPEN}" xmlns:x="{XHTML}">
            <types><pous><pou name="MAIN" pouType="program">
                <actions><action name="Ready"><body><ST>
                    <x:xhtml>Flag := TRUE;</x:xhtml>
                </ST></body></action></actions>
                <transitions><transition name="ready"><body><ST>
                    <x:xhtml>Flag</x:xhtml>
                </ST></body></transition></transitions>
            </pou></pous></types>
        </project>"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.xml"
            output = Path(directory) / "st"
            source.write_text(xml, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"duplicate output name: MAIN\.ready"):
                convert(source, output)
            self.assertEqual(list(output.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
