"""XSD and sample XML flattening for Excel."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import load_workbook

from rag_core.tables.xml_export import sample_rows, schema_sheets, write_workbook

XSD = """<?xml version="1.0"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:complexType name="Bk_Flag"><xs:sequence><xs:element name="value"><xs:simpleType>
    <xs:restriction base="xs:string"><xs:maxLength value="1"/>
      <xs:enumeration value="0"><xs:annotation><xs:documentation>Key '0' = Label 'No'</xs:documentation></xs:annotation></xs:enumeration>
      <xs:enumeration value="1"><xs:annotation><xs:documentation>Key '1' = Label 'Yes'</xs:documentation></xs:annotation></xs:enumeration>
    </xs:restriction></xs:simpleType></xs:element></xs:sequence></xs:complexType>
  <xs:element name="Root"><xs:complexType><xs:sequence>
    <xs:element name="A1" minOccurs="0"><xs:complexType><xs:all>
      <xs:element name="A1_Flag"><xs:complexType><xs:complexContent><xs:extension base="Bk_Flag"/></xs:complexContent></xs:complexType></xs:element>
    </xs:all></xs:complexType></xs:element>
  </xs:sequence></xs:complexType></xs:element>
</xs:schema>"""
XML = '<Root type="schema"><A1 type="group"><A1_Flag type="item"><value> 1 </value></A1_Flag></A1></Root>'


class ExportTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_schema_paths_types_and_labels(self):
        (self.root / "s.xsd").write_text(XSD)
        sheets = schema_sheets(self.root / "s.xsd")
        paths = {r["xml_path"]: r for r in sheets["elements"]}
        self.assertEqual(paths["Root/A1/A1_Flag"]["type"], "Bk_Flag")
        self.assertEqual((paths["Root/A1"]["child_count"], paths["Root/A1"]["min_occurs"]), (1, "0"))
        enums = {r["value"]: r["label"] for r in sheets["enumerations"]}
        self.assertEqual(enums, {"0": "No", "1": "Yes"})
        flag = next(r for r in sheets["types"] if r["type"] == "Bk_Flag")
        self.assertEqual((flag["enumeration_count"], flag["maxLength"]), (2, "1"))

    def test_sample_values_and_workbook(self):
        (self.root / "x.xml").write_text(XML)
        rows = sample_rows(self.root / "x.xml")
        self.assertEqual(rows, [{"row": 1, "xml_path": "Root/A1/A1_Flag", "element": "A1_Flag",
                                 "group_path": "Root/A1", "value": "1"}])
        book = write_workbook(self.root / "out" / "x.xlsx", {"items": rows, "empty": []})
        sheet = load_workbook(book)["items"]
        self.assertEqual([c.value for c in sheet[1]], ["row", "xml_path", "element", "group_path", "value"])
        self.assertEqual(sheet["E2"].value, "1")
        self.assertEqual(load_workbook(book)["empty"]["A1"].value, "empty")
