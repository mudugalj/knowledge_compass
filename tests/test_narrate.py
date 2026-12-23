import tempfile
import unittest
from pathlib import Path

from rag_core.narrate import as_pages, element_sentence, enumeration_sentence, readable_path, sample_sentence, schema_narratives

XSD = Path(__file__).parent.parent / "data/mas610_raw/MAS610_1003_XML_Schema_v3.0_Dec2021.xsd"


class NarrateTests(unittest.TestCase):
    def test_paths_are_shown_once_per_level_and_unescaped(self):
        self.assertEqual(readable_path("A/A/Repeat_x0020_Group/D"), "A > Repeat Group > D")

    def test_an_element_becomes_one_sentence_with_hidden_metadata(self):
        row = {"xml_path": "R/Cell", "element": "Cell", "depth": 1, "min_occurs": "0", "max_occurs": "1",
               "type": "Number", "child_count": 0, "documentation": "Total assets."}
        item = element_sentence(row, "S")
        self.assertIn("optional", item["text"])
        self.assertIn("Total assets.", item["text"])
        self.assertNotIn("kind", item["text"])
        self.assertEqual(item["metadata"]["path"], "R/Cell")

    def test_an_enumeration_value_carries_its_label(self):
        item = enumeration_sentence({"type": "Cur", "value": "SGD", "label": "Singapore Dollar", "documentation": ""}, "S")
        self.assertIn("SGD meaning Singapore Dollar", item["text"])

    def test_a_sample_value_is_a_sentence(self):
        row = {"xml_path": "R/G/Cell", "element": "Cell", "group_path": "R/G", "value": "244"}
        self.assertEqual(sample_sentence(row, "S")["text"], "In the XML file S, Cell (under R > G) has the value 244.")

    def test_plain_xml_without_the_value_layout_is_still_narrated(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sub.xml"
            path.write_text("<Root><Level>Bank</Level><Code>T1</Code></Root>")
            texts = [p["text"] for p in as_pages(path)]
        self.assertEqual(len(texts), 2)
        self.assertIn("Level (under Root) has the value Bank", texts[0])

    @unittest.skipUnless(XSD.exists(), "MAS610 sample data not present")
    def test_pages_carry_hidden_metadata_and_a_citable_location(self):
        page = as_pages(XSD)[0]
        self.assertEqual(page["source_type"], "narrative")
        self.assertTrue(page["location"].startswith("element="))
        self.assertEqual(page["fields"]["kind"], "element")

    @unittest.skipUnless(XSD.exists(), "MAS610 sample data not present")
    def test_the_mas610_schema_gives_one_sentence_per_row(self):
        self.assertEqual(len(schema_narratives(XSD)), 3500 + 71 + 1161)


if __name__ == "__main__":
    unittest.main()
