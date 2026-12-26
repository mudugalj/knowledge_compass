"""Scoring answers and sources, comparing chunking, and settings from the command line."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import TestCase

from rag.evaluate import (abstained, answer_ok, best, evaluate, facts_ok, load_queries, markdown_report, parse_settings, score,
                          source_ok, summary)
from rag.retrieval import Settings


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


CASE = {"query": "q", "facts": ["14 days"]}


def row(text, parent=None):
    return {"text": text, "parent_text": parent}


class Compare(TestCase):
    def test_score_reports_hits_at_k_and_mrr(self):
        cases = [CASE, {"query": "q2", "facts": ["x"]}]
        pages = {"q": [row("a"), row("14 days")], "q2": [row("short", parent="has x in it")]}
        result = score(cases, lambda query: pages[query])
        self.assertEqual((result["recall@1"], result["recall@3"], result["mrr"]), (0.5, 1.0, 0.75))

    def test_fixed_wins_unless_another_clearly_beats_it(self):
        def result(strategy, hit3, mrr):
            return {"strategy": strategy, "recall@3": hit3, "mrr": mrr}
        self.assertEqual(best([result("fixed", 0.73, 0.73), result("structure", 0.82, 0.68)]), "fixed")
        self.assertEqual(best([result("fixed", 0.5, 0.5), result("structure", 0.8, 0.6)]), "structure")


class CommandLine(TestCase):
    def test_settings_go_on_top_of_the_project_profile(self):
        chosen = parse_settings(["lexical=0.5", "diversify=false", "rewrite=llm"], Settings(synonyms=True))
        self.assertEqual((chosen.lexical, chosen.diversify, chosen.rewrite, chosen.synonyms), (0.5, False, "llm", True))
        with self.assertRaisesRegex(ValueError, "Unknown setting"):
            parse_settings(["magic=1"], Settings())


if __name__ == "__main__":
    unittest.main()
