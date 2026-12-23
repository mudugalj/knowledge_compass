"""Answer and source checks for questions with known answers."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from rag_core.suite import (abstained, answer_ok, evaluate, facts_ok, load_queries, markdown_report,
                            source_ok, summary)


def case(**kw):
    return {"id": "q", "query": "?", "tags": [], "answer": "", "facts": [], "negative": False, "sources": [], **kw}


class SuiteTests(TestCase):
    def test_answer_matching_ignores_order_filler_and_case(self):
        self.assertTrue(answer_ok("Reporting Level and Business Code.", "The fields are business code, reporting level"))
        self.assertFalse(answer_ok("Bank and MerchantBank.", "Only Bank is allowed"))
        self.assertFalse(answer_ok("Bank", ""))

    def test_facts_must_all_appear_ignoring_markdown_and_spacing(self):
        self.assertTrue(facts_ok(["18.3%", "port strike"], "APAC fell **18.3 %** after a Port Strike."))
        self.assertFalse(facts_ok(["18.3%", "port strike"], "APAC fell 18.3%."))
        self.assertFalse(facts_ok([], "anything"))

    def test_abstention_detection(self):
        self.assertTrue(abstained("Insufficient evidence. Narrow the question."))
        self.assertFalse(abstained("The answer is 5."))

    def test_source_needs_document_and_any_listed_page(self):
        row = {"source_file": "notes/sample_notice.pdf", "location": "x::page=2", "page": 2}
        self.assertTrue(source_ok({"document": "sample_notice.pdf", "pages": [1, 2]}, [row]))
        self.assertFalse(source_ok({"document": "sample_notice.pdf", "page_number": 1}, [row]))
        self.assertTrue(source_ok({"any_of": ["other.pdf", "sample_notice.pdf"]}, [row]))
        text_twin = {"source_file": "revenue.xlsx (rows)", "location": "revenue.xlsx (rows)::sheet=Revenue;rows=2-9"}
        self.assertTrue(source_ok({"document": "revenue.xlsx"}, [text_twin]))
        table = {"source_file": "minimal.xlsx · Report", "location": "minimal.xlsx · Report::row=2"}
        self.assertTrue(source_ok({"document": "minimal.xlsx"}, [table]))

    def test_evaluate_scores_answer_facts_and_negatives(self):
        rows = [{"source_file": "f.pdf", "location": "f.pdf::page=1", "page": 1}]
        cases = [case(id="a", answer="Blue", sources=[{"document": "f.pdf"}]),
                 case(id="b", facts=["42"]),
                 case(id="c", negative=True)]
        replies = {"a": "It is blue", "b": "The value is 42", "c": "Insufficient evidence."}
        ids = {"?": iter("abc")}
        results = evaluate(cases, lambda q: rows, lambda q, r: replies[next(ids["?"])])
        self.assertEqual([r["answer_ok"] for r in results], [True, True, True])
        self.assertEqual(summary(results), {"source_found": "1/1", "answer_ok": "3/3"})
        self.assertIn("| a |", markdown_report("T", results))

    def test_a_retrieval_error_is_recorded_not_raised(self):
        def refuse(query):
            raise ValueError("Source changed.")
        result = evaluate([case(answer="x", sources=[{"document": "f"}])], refuse, lambda q, r: "x")[0]
        self.assertEqual((result["source_found"], result["error"]), (False, "ValueError: Source changed."))

    def test_load_queries_accepts_sparse_entries(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "q.json"
            path.write_text(json.dumps({"queries": [{"id": "a", "query": "q"}]}))
            self.assertEqual(load_queries(path)[0]["sources"], [])
