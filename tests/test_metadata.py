import unittest
from pathlib import Path

from rag_chunking.strategies.metadata import enrich
from rag_core.metadata import (cite_label, doc_type, document_metadata, enrich_pages, metadata_bonus, page_heading,
                               periods, prefix, question_hints)
from rag_core.retrieval import hybrid_search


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

    def test_citations_read_like_a_title_page_and_section(self):
        row = {"metadata": {"title": "Board Report 2025Q2"}, "location": "reports/b.pdf::page=2",
               "heading_path": ["Regional position"], "source_file": "reports/b.pdf"}
        self.assertEqual(cite_label(row), "Board Report 2025Q2 · p. 2 · Regional position")
        self.assertEqual(prefix({}), "")


if __name__ == "__main__":
    unittest.main()
