"""Table rows rendered as citable text passages."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import Workbook

from rag_core.connectors import get_connector
from rag_core.connectors.capabilities import detect, is_document
from rag_core.connectors.table_text import group_rows, render_row


class TableTextTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_row_rendering_skips_empty_cells(self):
        self.assertEqual(render_row(["a", "b", "c"], ["1", None, ""], 5), "row 5: a: 1")

    def test_groups_keep_whole_rows_under_the_limit(self):
        lines = [(n, "x" * 40) for n in range(2, 12)]
        groups = group_rows(lines, limit=100)
        self.assertEqual([g[0][0] for g in groups], [2, 4, 6, 8, 10])
        self.assertTrue(all(len(g) == 2 for g in groups))

    def test_csv_pages_cite_row_ranges(self):
        path = self.root / "rev.csv"
        with path.open("w", newline="") as stream:
            csv.writer(stream).writerows([["region", "revenue"], ["APAC", "10"], ["EMEA", "20"]])
        pages = get_connector("table_text").read_pages(path)
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]["location"], "rows=2-3")
        self.assertIn("row 3: region: EMEA; revenue: 20", pages[0]["text"])

    def test_every_worksheet_becomes_its_own_pages(self):
        book = Workbook()
        book.active.title = "Revenue"
        book.active.append(["quarter", "amount"])
        book.active.append(["Q1", 5])
        book.create_sheet("Targets").append(["quarter", "target"])
        book["Targets"].append(["Q1", 6])
        path = self.root / "b.xlsx"
        book.save(path)
        pages = get_connector("table_text").read_pages(path)
        self.assertEqual([p["location"] for p in pages], ["sheet=Revenue;rows=2-2", "sheet=Targets;rows=2-2"])
        self.assertEqual([p["page"] for p in pages], [1, 2])

    def test_it_is_a_document_connector_and_never_hijacks_detection(self):
        self.assertTrue(is_document({"connector": "table_text"}))
        (self.root / "a.xsd").write_text("<x/>")
        self.assertEqual(detect(self.root / "a.xsd")[0], "xml")
