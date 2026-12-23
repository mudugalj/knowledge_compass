import unittest

from rag_core.plan import CHUNKS, DATABASE, TABLE, describe, file_format


class Plan(unittest.TestCase):
    def test_each_kind_of_member_says_where_it_goes_and_how(self):
        pdf = describe({"label": "notes/a.pdf", "connector": "pdf_text"}, "fixed+metadata")
        self.assertEqual((pdf.format, pdf.goes_to), ("PDF", CHUNKS))
        self.assertIn("page by page", pdf.technique)
        self.assertIn("hidden title", pdf.technique)
        md = describe({"label": "a.md", "connector": "markdown"}, "fixed")
        self.assertIn("heading", md.technique)
        self.assertIn("plain", md.technique)
        big = describe({"label": "t.parquet", "connector": "sql_big", "tables": [{}]}, "fixed+metadata")
        self.assertEqual((big.format, big.goes_to), ("Parquet", DATABASE))
        self.assertIn("not chunked", big.technique)
        table = describe({"label": "s.xlsx", "connector": "excel_data", "binding": {}}, "fixed+metadata")
        self.assertEqual(table.goes_to, TABLE)
        twin = describe({"label": "s.xlsx (rows)", "connector": "table_text"}, "fixed+metadata")
        self.assertEqual((twin.format, twin.goes_to), ("Excel", CHUNKS))

    def test_unknown_extensions_are_called_other(self):
        self.assertEqual(file_format("x.bin"), "Other")


if __name__ == "__main__":
    unittest.main()
