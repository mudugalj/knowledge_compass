import unittest

from rag_core.chunk_compare import best, explain, hit_rank, score, with_metadata

CASE = {"query": "q", "facts": ["14 days"]}


def row(text, parent=None):
    return {"text": text, "parent_text": parent}


class Compare(unittest.TestCase):
    def test_hit_rank_needs_every_fact_in_one_passage_and_ignores_spacing_and_case(self):
        rows = [row("nothing here"), row("due **14  Days** after month end")]
        self.assertEqual(hit_rank(CASE, rows), 2)
        self.assertIsNone(hit_rank({"facts": ["14 days", "quarterly"]}, rows))

    def test_a_parent_section_counts_as_context(self):
        self.assertEqual(hit_rank(CASE, [row("short", parent="within 14 days of the month")]), 1)

    def test_score_reports_hits_at_k_and_mrr(self):
        cases = [CASE, {"query": "q2", "facts": ["x"]}]
        pages = {"q": [row("a"), row("14 days")], "q2": [row("x")]}
        result = score(cases, lambda query: pages[query])
        self.assertEqual((result["recall@1"], result["recall@3"]), (0.5, 1.0))
        self.assertAlmostEqual(result["mrr"], 0.75)
        # precision@3: q holds the answer in 1 of its 2 passages, q2 in 1 of 1 (divided by k=3 for both)
        self.assertAlmostEqual(result["precision@3"], (1 / 3 + 1 / 3) / 2)
        self.assertAlmostEqual(result["precision@1"], 0.5)

    def test_fixed_wins_unless_another_clearly_beats_it(self):
        def result(strategy, hit3, mrr):
            return {"strategy": strategy, "recall@3": hit3, "mrr": mrr, "questions": 11}

        self.assertEqual(best([result("fixed", 0.73, 0.73), result("structure", 0.82, 0.68)]), "fixed")
        self.assertEqual(best([result("fixed", 0.5, 0.5), result("structure", 0.8, 0.6)]), "structure")
        self.assertEqual(best([result("fixed", 0.5, 0.5), result("semantic", 0.8, 0.4)]), "fixed")

    def test_the_recommendation_is_explained_with_numbers(self):
        rows = [{"strategy": "fixed", "recall@3": 0.73, "mrr": 0.73, "questions": 11},
                {"strategy": "structure", "recall@3": 0.82, "mrr": 0.68, "questions": 11}]
        self.assertIn("Keeping fixed", explain(rows, "fixed"))
        self.assertIn("0.82", explain(rows, "fixed"))
        better = [rows[0] | {"recall@3": 0.5, "mrr": 0.5}, rows[1] | {"recall@3": 0.9, "mrr": 0.8}]
        self.assertIn("beats fixed", explain(better, "structure"))

    def test_metadata_is_added_once(self):
        self.assertEqual((with_metadata("fixed"), with_metadata("fixed+metadata")), ("fixed+metadata", "fixed+metadata"))


if __name__ == "__main__":
    unittest.main()
