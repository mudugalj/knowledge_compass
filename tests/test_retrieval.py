"""Scoring, retrieval switches, project profiles, extra queries and tracing: no model, no index."""

import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import TestCase, mock

from rag import retrieval, tracing
from rag.collection import diversify
from rag.retrieval import (CorpusStats, ScoringContext, Settings, bm25, cosine, decompose_rules, expand, for_scope,
                           hybrid_search, scoring_context, tokenize, using)

tokens = tokenize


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


def rec(chunk_id, text):
    return {"chunk_id": chunk_id, "text": text, "vector": [1.0, 0.0], "metadata": {}, "location": chunk_id}


class Tokens(unittest.TestCase):
    def test_codes_split_by_default_and_kept_whole_on_request(self):
        self.assertEqual(tokenize("Report B2_2_I cell J9"), ["report", "b2", "2", "i", "cell", "j9"])
        self.assertEqual(tokenize("Report B2_2_I cell J9", keep_codes=True), ["report", "b2_2_i", "cell", "j9"])
        self.assertEqual(tokens("Bk_Number 19", True), ["bk_number", "19"])


class Rarity(unittest.TestCase):
    def test_a_common_term_weighs_less_than_a_rare_one(self):
        texts = ["MAS notice"] * 90 + ["SSIC code"] * 2 + ["other"] * 8
        stats = CorpusStats.build(texts)
        self.assertLess(stats.rarity(stats.df["mas"]), 0.1)
        self.assertGreater(stats.rarity(stats.df["ssic"]), 0.8)

    def test_rarity_weighting_stops_a_common_acronym_from_deciding(self):
        # Every passage but the answer says MAS; the answer uses the question's other words.
        records = [rec(str(i), "MAS notice general text") for i in range(9)] + [rec("answer", "powers to require information")]
        question = "What powers does MAS have to require information?"
        context = ScoringContext([r["text"] for r in records])
        with scoring_context(context):
            with using(Settings(lexical=0.35)):
                before = hybrid_search(question, records, [1.0, 0.0], 10)
            with using(Settings(lexical=0.35, acronym_idf=True)):
                after = hybrid_search(question, records, [1.0, 0.0], 10)
        self.assertNotEqual(before[0]["chunk_id"], "answer")  # the full MAS bonus wins
        self.assertEqual(after[0]["chunk_id"], "answer")       # MAS is everywhere, so it counts for little

    def test_dataset_wide_rarity_differs_from_per_file(self):
        small_file = [tokens("deadline for returns"), tokens("deadline for forms")]
        stats = CorpusStats.build(["deadline for returns", "deadline for forms"] + ["unrelated text"] * 98)
        per_file = bm25({"deadline"}, small_file)
        dataset = bm25({"deadline"}, small_file, stats)
        self.assertGreater(dataset[0], per_file[0])  # rare in the dataset, common inside its own small file


class Synonyms(unittest.TestCase):
    def test_a_synonym_counts_as_the_acronym(self):
        records = [rec("act", "the Authority may require any bank to furnish information"),
                   rec("faq", "banks submit returns to the regulator")]
        groups = [["MAS", "the Authority", "Monetary Authority of Singapore"]]
        context = ScoringContext([r["text"] for r in records], groups)
        with scoring_context(context):
            with using(Settings()):
                plain = {r["chunk_id"]: r["acronym"] for r in hybrid_search("Powers of MAS", records, [1.0, 0.0], 2)}
            with using(Settings(synonyms=True)):
                linked = {r["chunk_id"]: r["acronym"] for r in hybrid_search("Powers of MAS", records, [1.0, 0.0], 2)}
        self.assertEqual(plain["act"], 0)
        self.assertGreater(linked["act"], 0)
        self.assertEqual(linked["faq"], 0)


class Profiles(unittest.TestCase):
    def test_profile_applies_case_insensitively_and_strips_the_workspace_prefix(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profiles.json"
            path.write_text(json.dumps({"mas610": {"settings": {"lexical": 0}, "synonyms": [["MAS", "the Authority"]]}}))
            with mock.patch.object(retrieval, "PROFILES", path):
                self.assertEqual(for_scope("Workspace · MAS610").lexical, 0)
                self.assertEqual(for_scope("other").lexical, Settings().lexical)
                self.assertEqual(retrieval.synonym_groups("MAS610"), [["MAS", "the Authority"]])


class Tracing(unittest.TestCase):
    def test_spans_nest_and_time(self):
        with tracing.run("ask", question="q") as trace:
            with tracing.span("retrieve") as outer:
                outer.set(passages=3)
                with tracing.span("generate", "model"):
                    tracing.note(tokens_in=100, tokens_out=20)
        root, retrieve, generate = trace.spans
        self.assertEqual((retrieve.parent, generate.parent), (root.id, retrieve.id))
        self.assertEqual(generate.attrs, {"tokens_in": 100, "tokens_out": 20})
        self.assertTrue(all(s.status == "ok" and s.ms is not None for s in trace.spans))
        self.assertEqual(trace.totals()["tokens_in"], 100)

    def test_an_error_is_recorded_and_raised(self):
        with self.assertRaises(ValueError):
            with tracing.run("ask") as trace:
                with tracing.span("sql.run", "store"):
                    raise ValueError("no such table")
        self.assertEqual(trace.spans[1].status, "error")
        self.assertIn("no such table", trace.spans[1].error)
        self.assertEqual(trace.spans[0].status, "error")

    def test_no_run_means_no_cost(self):
        with tracing.span("anything") as span:
            span.set(x=1)
            tracing.note(y=2)
        self.assertFalse(tracing.active())

    def test_listeners_get_start_and_end_and_a_bad_listener_is_ignored(self):
        events = []
        with tracing.run("ask", listeners=[lambda e: events.append(e["event"]), lambda e: 1 / 0]):
            with tracing.span("step"):
                pass
        self.assertEqual(events, ["span.start", "span.start", "span.end", "span.end"])

    def test_bind_carries_the_trace_into_a_thread(self):
        with tracing.run("ask") as trace:
            with tracing.span("parent") as parent:
                def work():
                    with tracing.span("child"):
                        pass
                worker = threading.Thread(target=tracing.bind(work))
                worker.start()
                worker.join()
        self.assertEqual(trace.spans[-1].parent, parent.id)

    def test_long_values_are_cut(self):
        with tracing.run("ask") as trace:
            with tracing.span("s", text="x" * 5000, items=list(range(50))):
                pass
        attrs = trace.spans[1].attrs
        self.assertLess(len(attrs["text"]), 2100)
        self.assertEqual(len(attrs["items"]), 21)


def record(chunk_id, text, vector):
    return {"chunk_id": chunk_id, "text": text, "vector": vector, "metadata": {}, "location": chunk_id}


class Switches(unittest.TestCase):
    rows = [record("a", "deadline for monthly returns is 14 days", [1.0, 0.0]),
            record("b", "unrelated passage about capital", [0.0, 1.0])]

    def test_defaults_match_the_documented_formula(self):
        self.assertEqual(Settings().label(), "baseline")
        self.assertEqual((Settings().lexical, Settings().acronym, Settings().metadata), (0.35, 0.75, 0.8))

    def test_dense_off_leaves_only_word_match(self):
        with using(Settings(dense=False)):
            top = hybrid_search("monthly deadline", self.rows, [0.0, 1.0], 2)
        self.assertEqual(top[0]["chunk_id"], "a")  # the word match wins even though the vector points at b

    def test_lexical_off_leaves_only_similarity(self):
        with using(Settings(lexical=0)):
            top = hybrid_search("monthly deadline", self.rows, [0.0, 1.0], 2)
        self.assertEqual(top[0]["chunk_id"], "b")

    def test_labels_and_validation(self):
        self.assertEqual(Settings(lexical=0, rerank="m").label(), "lexical=0 · rerank")
        self.assertEqual(Settings.from_dict({"diversify": False, "junk": 1}).label(), "no diversify")
        with self.assertRaises(ValueError):
            Settings(decompose="always")


class Queries(unittest.TestCase):
    def test_rules_split_a_two_part_question(self):
        parts = decompose_rules("What is the deadline for B1 and which cells feed C29?")
        self.assertEqual(parts, ["What is the deadline for B1", "which cells feed C29"])

    def test_one_question_is_not_split(self):
        self.assertEqual(decompose_rules("What are assets and liabilities of a bank?"), [])

    def test_expand_keeps_the_question_first_and_survives_a_failing_model(self):
        def broken(_):
            raise RuntimeError("model down")
        with tracing.run("ask") as trace:
            queries = expand("What is B1?", Settings(rewrite="llm"), broken)
        self.assertEqual(queries, ["What is B1?"])
        self.assertTrue(trace.spans[1].attrs["failed"].startswith("RuntimeError"))

    def test_llm_rewrite_adds_one_query(self):
        queries = expand("Deadline for monthly returns?", Settings(rewrite="llm"),
                         lambda _: "monthly return submission deadline days Notice 610")
        self.assertEqual(len(queries), 2)


class Diversity(TestCase):
    def test_rows_of_one_table_do_not_crowd_out_a_policy(self):
        rows = [{"source_file": "incidents (rows)", "source_type": "table_text", "score": 1 - i / 100} for i in range(8)]
        policy = {"source_file": "policy.pdf", "source_type": "pdf_text", "score": 0.1}
        top = diversify(rows + [policy], 6)
        self.assertIn(policy, top)
        self.assertEqual(len(top), 6)
        self.assertEqual(len(diversify(rows, 4)), 4)  # a single source still fills the list


if __name__ == "__main__":
    unittest.main()
