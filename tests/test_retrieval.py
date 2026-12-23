"""Retrieval scoring, optional reranking and the benchmark metrics."""

from unittest import TestCase

from rag_core.benchmark import run, score_case
from rag_core.retrieval import bm25, cosine, hybrid_search, tokens


def rows(*texts):
    return [dict(chunk_id=str(i), text=t, vector=[1.0, 0.0]) for i, t in enumerate(texts)]


class RetrievalTests(TestCase):
    def test_bm25_matches_whole_words_only(self):
        scores = bm25({"art"}, [tokens("an article about law"), tokens("the art of law")])
        self.assertEqual(scores[0], 0)
        self.assertGreater(scores[1], 0)

    def test_rare_term_outweighs_common_term(self):
        docs = [tokens("loan policy"), tokens("loan rate"), tokens("loan haircut")]
        scores = bm25({"loan", "haircut"}, docs)
        self.assertEqual(max(range(3), key=scores.__getitem__), 2)

    def test_keyword_breaks_a_semantic_tie(self):
        found = hybrid_search("What is the haircut?", rows("general notes", "the haircut is 5%"), [1.0, 0.0], 2)
        self.assertEqual(found[0]["chunk_id"], "1")
        self.assertEqual(cosine([1, 0], [1, 0]), 1.0)

    def test_acronym_boost(self):
        found = hybrid_search("Explain LCR", rows("liquidity rules", "the LCR ratio"), [1.0, 0.0], 2)
        self.assertEqual(found[0]["chunk_id"], "1")

    def test_reranker_reorders_and_keeps_limit(self):
        data = rows("alpha", "beta", "gamma")
        found = hybrid_search("q", data, [1.0, 0.0], 2, reranker=lambda q, p: [p_.startswith("g") for p_ in p])
        self.assertEqual(found[0]["chunk_id"], "2")
        self.assertEqual(len(found), 2)


class BenchmarkTests(TestCase):
    def test_metrics(self):
        self.assertEqual(score_case(["a", "b"], ["b", "z"]), {"recall": .5, "rr": .5})
        self.assertEqual(score_case([], ["a"]), {"recall": 0.0, "rr": 0.0})

    def test_run_skips_questions_without_expected_locations(self):
        def row(key):
            return {"source_file": "f", "location": key}

        result = run(lambda q, k: [row("page=1"), row("page=2")],
                     [{"question": "q1", "expected": ["f | page=2"]}, {"question": "q2", "expected": []}], 5)
        self.assertEqual((result["questions"], result["recall_at_k"], result["mrr"]), (1, 1.0, 0.5))


class RerankerLoadTests(TestCase):
    def test_loading_the_submodule_keeps_the_pipeline_working(self):
        import rag_core.retrieval.rerank  # noqa: F401  (a name clash once broke hybrid_search after this import)
        found = hybrid_search("q", rows("a", "b"), [1.0, 0.0], 1, reranker=lambda q, p: [0, 1])
        self.assertEqual(found[0]["chunk_id"], "1")
