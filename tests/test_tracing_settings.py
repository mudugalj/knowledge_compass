"""Tracing spans, retrieval switches and query expansion: no model, no index."""

import threading
import unittest

from rag_core import tracing
from rag_core.retrieval import hybrid_search
from rag_core.retrieval.queries import decompose_rules, expand
from rag_core.retrieval.settings import Settings, using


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


if __name__ == "__main__":
    unittest.main()
