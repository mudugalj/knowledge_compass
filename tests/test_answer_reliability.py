"""Numbered citations, exact SQL over narrated samples, and subject-specific answer models."""

import unittest
from unittest.mock import Mock

from rag_core.catalog import candidates, in_scope
from rag_core.collection import RAGCollection
from rag_core.evidence import respond, ungrounded
from rag_core.generation.prompt import cited_locations, numbered_evidence
from rag_evidence_app.citations import format_answer


def row(source, location, text="x", **extra):
    return {"source_file": source, "location": f"{source}::{location}", "text": text, "chunk": 1, **extra}


class NumberedCitations(unittest.TestCase):
    def test_the_model_sees_numbers_and_the_app_gets_exact_locations(self):
        evidence = [row("reference/book.xlsx (rows)", "sheet=report_overview;rows=6-7;passage=2", "B2_2_I has 244"),
                    row("Data tables taxonomy", "sql", "SQL: SELECT 1")]
        text, labels = numbered_evidence(evidence)
        self.assertTrue(text.startswith("[S1] (source: reference/book.xlsx (rows)::sheet=report_overview"))
        self.assertIn("[S2] (source: Data tables taxonomy::sql)", text)
        answer = cited_locations("244 points [S1]. Both [S1, S2], also (S2).", labels)
        rendered, cited, unknown = format_answer(answer, evidence)
        self.assertEqual(cited, {e["location"] for e in evidence})
        self.assertFalse(unknown)
        self.assertNotIn("[S", rendered)

    def test_a_number_the_evidence_lacks_is_left_for_the_app_to_flag(self):
        self.assertEqual(cited_locations("Made up [S9].", {"S1": "a.pdf::page=1"}), "Made up [S9].")

    def test_respond_numbers_the_evidence_and_maps_the_answer_back(self):
        generator = Mock()
        generator.answer.return_value = "Due in 14 days [S1]."
        evidence = [row("notice.pdf", "page=2", "no later than 14 days", source_connector="pdf_text")]
        answer = respond(generator, "When?", evidence, "old context", [])["answer"]
        self.assertIn("[S1]", generator.answer.call_args.args[1])
        self.assertEqual(answer, "Due in 14 days [notice.pdf::page=2].")


class ExactQueryBeatsSamples(unittest.TestCase):
    def collection(self):
        group = RAGCollection.__new__(RAGCollection)
        group.pipelines = [({"label": "ref/taxonomy.csv (rows)", "path": "/d/ref/taxonomy.csv", "connector": "table_text"}, None),
                           ({"label": "notice.pdf", "path": "/d/notice.pdf", "connector": "pdf_text"}, None)]
        return group

    def test_narrated_rows_of_a_table_the_query_read_are_dropped(self):
        documents = [row("ref/taxonomy.csv (rows)", "rows=1-9"), row("notice.pdf", "page=1")]
        sql = [{"metadata": {"operation": "sql", "files": ["/d/ref/taxonomy.csv"], "truncated": False}}]
        kept = self.collection().superseded(documents, sql)
        self.assertEqual([d["source_file"] for d in kept], ["notice.pdf"])

    def test_a_cut_off_result_keeps_the_rows(self):
        documents = [row("ref/taxonomy.csv (rows)", "rows=1-9")]
        sql = [{"metadata": {"operation": "sql", "files": ["/d/ref/taxonomy.csv"], "truncated": True}}]
        self.assertEqual(self.collection().superseded(documents, sql), documents)


class GroundedValues(unittest.TestCase):
    evidence = [{"location": "Data tables taxonomy::sql", "text": "| report | cells |\n| I_FX_IR_I | 2140 |"},
                {"location": "Cell lookup C19 B1::cell", "text": "Data type: Bk_Number 19 - 9\nUsed by: C29 TOTAL"}]

    def test_copied_values_pass_and_changed_ones_are_named(self):
        self.assertEqual(ungrounded("I_FX_IR_I has 2,140 cells [S1]. C29 uses it.", self.evidence), [])
        self.assertEqual(ungrounded("I_FX_IR_II has 2,410 cells; C20 uses it.", self.evidence),
                         ["I_FX_IR_II", "C20", "2,410"])

    def test_the_question_citations_and_list_numbers_are_not_flagged(self):
        self.assertEqual(ungrounded("1. Report B7 is not listed [Data tables taxonomy::sql] (S1).", self.evidence,
                                    "What does report B7 contain?"), [])


class SubjectModels(unittest.TestCase):
    def test_the_mas610_adapter_is_offered_only_for_mas610(self):
        key = "disk:qwen3-4b-mas610-run2"
        self.assertTrue(in_scope(key, "Workspace · MAS610"))
        self.assertTrue(in_scope(key, "mas610"))
        self.assertFalse(in_scope(key, "acme"))
        self.assertNotIn(key, candidates("answer", "biochem"))
        self.assertIn(key, candidates("answer", "MAS-610 notices"))
        self.assertIn("disk:qwen3-8b", candidates("answer", "acme"))
        self.assertIn(key, candidates("answer"))  # no scope: the CLI and tests see every model


if __name__ == "__main__":
    unittest.main()
