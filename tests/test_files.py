"""Reading any file, splitting it into passages, and the metadata derived from it."""

import csv
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
import unittest.mock
from zipfile import ZipFile

from openpyxl import Workbook

from rag import readers
from rag.chunking import chunk_page, enrich
from rag.metadata import doc_type, document_metadata, enrich_pages, metadata_bonus, page_heading, periods, prefix, question_hints
from rag.readers import chosen_columns, detect, group_rows, read_pages, render_row, text_columns
from rag.retrieval import hybrid_search


class Folder(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def write(self, name, content):
        path = self.root / name
        path.write_bytes(content) if isinstance(content, bytes) else path.write_text(content)
        return path


class Formats(Folder):
    def test_every_format_is_routed_and_binaries_are_refused(self):
        for name, reader in (("a.pdf", "pdf_text"), ("a.MD", "markdown"), ("a.docx", "word"), ("a.pptx", "powerpoint"),
                             ("a.csv", "sql_big"), ("a.json", "sql_big"), ("a.parquet", "sql_big")):
            self.assertEqual(detect(self.root / name)[0], reader)
        self.assertEqual(detect(self.write("Main.java", "class A {}")), ("text", "JAVA"))
        self.assertEqual(detect(self.write("LICENSE", "MIT")), ("text", "Text"))
        self.assertIsNone(detect(self.write("logo.png", b"\x89PNG\0\0")))
        self.assertIsNone(detect(self.write("latin.dat", b"\xff\xfe\xfa" * 20)))
        self.assertIsNone(detect(self.write("empty.txt", "")))

    def test_a_character_cut_at_the_end_of_the_sample_is_still_text(self):
        self.assertEqual(detect(self.write("n.txt", "x" * 8191 + "é" * 10))[0], "text")

    def test_text_is_cited_by_line_range(self):
        path = self.write("notes.txt", "first\n\nthird\n")
        page = read_pages(path, "text")[0]
        self.assertEqual((page["location"], page["text"]), ("lines=1-3", "first\nthird"))

    def test_html_keeps_only_what_a_reader_sees(self):
        path = self.write("p.html", "<style>b{}</style><h1>Rules</h1><script>x()</script><p>Pay &amp; go</p>")
        text = read_pages(path, "text")[0]["text"]
        self.assertIn("Pay & go", text)
        self.assertNotIn("x()", text)
        self.assertNotIn("b{}", text)

    def test_word_headings_and_tables(self):
        ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        def para(text, style=""):
            mark = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
            return f"<w:p>{mark}<w:r><w:t>{text}</w:t></w:r></w:p>"
        cells = "".join(f"<w:tc>{para(t)}</w:tc>" for t in ("Grade", "Limit"))
        body = para("Travel", "Heading1") + para("Book early.") + para("Hotels", "Heading2") + f"<w:tbl><w:tr>{cells}</w:tr></w:tbl>"
        path = self.root / "p.docx"
        with ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", f"<w:document {ns}><w:body>{body}</w:body></w:document>")
        pages = read_pages(path, "word")
        self.assertEqual([p["heading_path"] for p in pages], [["Travel"], ["Travel", "Hotels"]])
        self.assertIn("Grade | Limit", pages[1]["text"])

    def test_markdown_sections_and_front_matter(self):
        path = self.write("a.md", "---\ntitle: Leave policy\n---\n# One\ntext\n```\n# not a heading\n```\n## Two\nmore\n")
        pages = read_pages(path, "markdown")
        self.assertEqual([p["heading_path"] for p in pages], [["One"], ["One", "Two"]])
        self.assertEqual(document_metadata(path, pages)["title"], "Leave policy")

    def test_a_broken_or_empty_file_is_a_clear_error(self):
        with self.assertRaisesRegex(ValueError, "could not be read"):
            read_pages(self.write("x.pdf", "not a pdf"), "pdf_text")
        with self.assertRaisesRegex(ValueError, "no readable text"):
            read_pages(self.write("x.md", " "), "markdown")


class TableText(Folder):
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
        pages = read_pages(path, "table_text")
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
        pages = read_pages(path, "table_text")
        self.assertEqual([p["location"] for p in pages], ["sheet=Revenue;rows=2-2", "sheet=Targets;rows=2-2"])
        self.assertEqual([p["page"] for p in pages], [1, 2])


def write(path: Path, rows: list[list]) -> Path:
    with path.open("w", newline="") as stream:
        csv.writer(stream).writerows(rows)
    return path


def tickets(n: int) -> list[list]:
    rng = random.Random(1)
    causes = ["db connection pool exhausted after the batch job", "expired ssl certificate on load balancer today"]
    return [["ticket_id", "severity", "opened_by", "root_cause"]] + [
        [f"INC{i}", rng.choice(["P1", "P2"]), rng.choice(["Ana", "Bo"]), rng.choice(causes)] for i in range(40)]


class TypedText(Folder):
    def test_big_tables_narrate_only_the_typed_text_and_keep_the_first_column(self):
        rows = tickets(40)
        names, body = rows[0], rows[1:]
        self.assertEqual(text_columns(names, body), [0, 3])
        path = write(self.root / "t.csv", rows)
        self.assertEqual(chosen_columns(path, names, body), list(range(4)))  # small: every column

    def test_a_sidecar_file_overrides_the_guess(self):
        rows = tickets(40)
        path = write(self.root / "t.csv", rows)
        (self.root / "t.narrate.txt").write_text("severity\n")
        self.assertEqual(chosen_columns(path, rows[0], rows[1:]), [0, 1])

    def test_pages_show_only_the_chosen_columns(self):
        self.enterContext(unittest.mock.patch.object(readers, "TEXT_ONLY_ABOVE", 10))
        path = write(self.root / "t.csv", tickets(40))
        page = read_pages(path, "table_text")[0]
        self.assertIn("columns: ticket_id, root_cause", page["text"])
        self.assertNotIn("severity:", page["text"])


class Chunking(unittest.TestCase):
    TEXT = "Leave rules\n\n" + "Staff get twenty days. " * 40 + "\n\nSick pay\n\n" + "Send a note on day three. " * 40

    def test_every_strategy_covers_the_text_within_the_size(self):
        def embed(text):
            return [1.0, 0.0] if "Staff" in text else [0.0, 1.0]
        for name in ("fixed", "structure", "hierarchical", "semantic+metadata"):
            with self.subTest(name):
                records = chunk_page(self.TEXT, 1, name, 300, 50, embed)
                self.assertTrue(all(len(r["text"]) <= 300 for r in records))
                self.assertIn("day three", " ".join(r["text"] for r in records))
                self.assertEqual(len({r["chunk_id"] for r in records}), len(records))

    def test_hierarchical_keeps_the_section_as_context(self):
        self.assertGreater(len(chunk_page(self.TEXT, 1, "hierarchical", 300, 50)[0]["parent_text"]), 300)

    def test_an_unknown_strategy_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Choose one strategy"):
            chunk_page("x", 1, "magic")


class DerivationTests(unittest.TestCase):
    def test_periods_accept_both_orders_and_add_the_year(self):
        self.assertEqual(periods("Board Report 2025Q2"), ["2025Q2", "2025"])
        self.assertEqual(periods("results for Q3 2024"), ["2024Q3", "2024"])
        self.assertEqual(periods("no dates here"), [])

    def test_document_type_comes_from_name_and_title(self):
        self.assertEqual(doc_type("revenue_recognition_policy"), "policy")
        self.assertEqual(doc_type("board_report_2025Q2"), "report")
        self.assertEqual(doc_type("something_else"), "document")

    def test_a_heading_is_a_short_first_line_not_a_sentence(self):
        self.assertEqual(page_heading("2. Regional position\nAPAC has recovered."), "Regional position")
        self.assertEqual(page_heading("This is a sentence that ends with a stop."), "")

    def test_title_prefers_front_matter_then_first_heading_then_file_name(self):
        path = Path("board_report_2025Q2.pdf")
        self.assertEqual(document_metadata(path, [{"text": "Harbourlight Board Report 2025Q2\nbody"}])["title"],
                         "Harbourlight Board Report 2025Q2")
        self.assertEqual(document_metadata(path, [{"text": "Hi"}])["title"], "board report 2025Q2")
        front = [{"text": "x", "fields": {"frontmatter.title": ["From front matter"]}}]
        self.assertEqual(document_metadata(path, front)["title"], "From front matter")

    def test_pdf_pages_get_a_heading_and_document_fields(self):
        pages = [{"page": 1, "text": "Overview\nbody text here."}, {"page": 2, "text": "Details\nmore."}]
        enrich_pages(Path("annual_report_2024.pdf"), pages, "pdf_text")
        self.assertEqual(pages[1]["heading_path"], ["Details"])
        self.assertEqual(pages[0]["fields"]["period"], ["2024"])
        self.assertEqual(pages[0]["fields"]["doc_type"], "report")


class UseTests(unittest.TestCase):
    def test_the_hidden_prefix_reaches_the_embedded_text_but_not_the_visible_text(self):
        record = {"text": "Revenue fell.", "page": 2, "heading_path": []}
        page = {"fields": {"title": "Board Report", "doc_type": "report", "period": ["2024Q3"]},
                "heading_path": ["Regional position"]}
        enrich(record, page)
        self.assertEqual(record["text"], "Revenue fell.")
        self.assertTrue(record["embedding_text"].startswith("Document: Board Report · report · 2024Q3"))
        self.assertIn("Section: Regional position", record["embedding_text"])

    def test_a_matching_period_scores_and_a_different_one_is_penalised(self):
        hints = question_hints("Why did revenue fall in 2024Q3?")
        self.assertEqual(metadata_bonus(hints, {"period": ["2024Q3", "2024"]})[0], 0.7)
        self.assertLess(metadata_bonus(hints, {"period": ["2025Q2", "2025"]})[0], 0)
        self.assertEqual(metadata_bonus(hints, {}), (0.0, []))

    def test_a_named_document_type_adds_to_the_bonus(self):
        score, why = metadata_bonus(question_hints("What does the policy say?"), {"doc_type": "policy"})
        self.assertEqual((score, why), (0.3, ["type policy"]))

    def test_the_bonus_breaks_ties_between_otherwise_equal_passages(self):
        def record(chunk, period):
            return {"chunk_id": chunk, "text": "revenue fell", "vector": [1.0, 0.0], "metadata": {"period": [period]}}

        ranked = hybrid_search("revenue fell 2024Q3", [record("a", "2025Q2"), record("b", "2024Q3")], [1.0, 0.0], 2)
        self.assertEqual([r["chunk_id"] for r in ranked], ["b", "a"])
        self.assertEqual(ranked[0]["metadata_match"], ["period 2024Q3"])

    def test_no_metadata_means_no_prefix(self):
        self.assertEqual(prefix({}), "")


if __name__ == "__main__":
    unittest.main()
