"""The FastAPI backend (server/) with a fake collection: no model, no index, no real dataset."""

import json
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from rag_core import tracing
from server import app as api
from server import runs

ROWS = [
    {"evidence_id": f"E{i}", "location": f"guide.md::line={i}", "source_file": "guide.md",
     "text": f"Passage {i}: residents are persons who live in Singapore.", "score": 0.9 - i / 10,
     "metadata": {"operation": ""}, "source_connector": "markdown", "chunking_strategy": "fixed"}
    for i in range(1, 5)
]
FINAL = ("done", "error", "cancelled")


class FakeCollection:
    sources = ["guide.md", "faq.md"]
    pipelines = {"guide.md": object()}
    big = {}

    def __init__(self, rows=ROWS):
        self.rows = rows
        self.answered_with = None

    def retrieve(self, question, limit):
        with tracing.span("retrieve.documents", "stage") as step:
            with tracing.span("embed.query", "model"):
                pass
            rows = [dict(r) for r in self.rows[:limit]]
            step.set(passages=len(rows))
        return rows

    def answer(self, question, rows, include_images=False):
        with tracing.span("generate", "model") as step:
            step.set(tokens_in=120, tokens_out=14)
        self.answered_with = [r["evidence_id"] for r in rows]
        return {"status": "generated", "answer": "Residents live in Singapore [guide.md::line=3]."}


def sse_events(response) -> list[dict]:
    return [json.loads(line[len("data: "):]) for line in response.iter_lines() if line.startswith("data: ")]


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"RAG_INDEX_DIR": self.tmp.name})
        self.env.start()
        self.collection = FakeCollection()
        self.opened = []
        self.saved_opener, self.saved_runs = api.engine.opener, dict(api.engine.runs)
        api.engine.runs.clear()
        api.engine.opener = self.open
        # No agents unless a test adds them: routing must not reach the real data/agents folder.
        self.team = mock.patch("rag_core.agent.harness.team", return_value=(None, []))
        self.team.start()
        self.client = TestClient(api.app)

    def tearDown(self):
        for run in api.engine.snapshot():  # release any run still waiting for a person
            try:
                run.decide([])
            except ValueError:
                pass
        for run in api.engine.snapshot():
            self.wait_for(run.id, FINAL)
        self.team.stop()
        api.engine.opener = self.saved_opener
        api.engine.runs.clear()
        api.engine.runs.update(self.saved_runs)
        self.env.stop()
        self.tmp.cleanup()

    def open(self, scope, model):
        self.opened.append((scope, model))
        return self.collection

    # ---- helpers ------------------------------------------------------------------------------------------
    def start(self, **body):
        payload = {"scope": "mas610", "question": "Who counts as a resident?", "model": "fake", "approve": "auto",
                   **body}
        response = self.client.post("/api/runs", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def wait_for(self, run_id, states, timeout=10):
        deadline = time.time() + timeout
        while time.time() < deadline:
            data = self.client.get(f"/api/runs/{run_id}").json()
            run = api.engine.get(run_id)
            # a finished run is complete once `done` is pushed (after it is saved)
            if data["status"] in states and (data["status"] not in FINAL or run is None or run._saved):
                return data
            time.sleep(0.02)
        self.fail(f"run {run_id} did not reach {states}; it is {data['status']}")


class Runs(ServerCase):
    def test_auto_run_reaches_done_with_answer_citations_and_spans(self):
        run_id = self.start()
        data = self.wait_for(run_id, FINAL)
        self.assertEqual(data["status"], "done", data["error"])
        self.assertIn("Residents live in Singapore", data["answer"])
        self.assertEqual(data["citations"], ["guide.md::line=3"])
        self.assertEqual(data["answer_status"], "generated")
        self.assertEqual([e["id"] for e in data["evidence"]], ["E1", "E2", "E3", "E4"])
        self.assertEqual(data["approved"], ["E1", "E2", "E3", "E4"])
        names = [s["name"] for s in data["spans"]]
        for name in ("question", "wait.model", "open.collection", "retrieve.documents", "embed.query",
                     "checkpoint.approval", "generate", "check.ungrounded"):
            self.assertIn(name, names)
        self.assertEqual(data["totals"]["tokens_in"], 120)
        self.assertEqual(self.opened, [("mas610", "fake")])
        self.assertEqual(self.collection.answered_with, ["E1", "E2", "E3", "E4"])

    def test_manual_run_waits_and_only_approved_rows_reach_the_answer(self):
        run_id = self.start(approve="manual")
        data = self.wait_for(run_id, ("awaiting_approval",))
        self.assertEqual(len(data["evidence"]), 4)
        self.assertIsNone(self.collection.answered_with)
        response = self.client.post(f"/api/runs/{run_id}/approve", json={"evidence_ids": ["E2", "E4"]})
        self.assertEqual(response.status_code, 200, response.text)
        data = self.wait_for(run_id, FINAL)
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["approved"], ["E2", "E4"])
        self.assertEqual(self.collection.answered_with, ["E2", "E4"])

    def test_empty_approval_cancels(self):
        run_id = self.start(approve="manual")
        self.wait_for(run_id, ("awaiting_approval",))
        self.assertEqual(self.client.post(f"/api/runs/{run_id}/approve", json={"evidence_ids": []}).status_code, 200)
        data = self.wait_for(run_id, FINAL)
        self.assertEqual(data["status"], "cancelled")
        self.assertEqual(data["answer"], "")
        self.assertIsNone(self.collection.answered_with)
        self.assertTrue(data["notes"])
        self.assertNotIn("generate", [s["name"] for s in data["spans"]])

    def test_approving_a_finished_run_is_a_conflict(self):
        run_id = self.start()
        self.wait_for(run_id, FINAL)
        self.assertEqual(self.client.post(f"/api/runs/{run_id}/approve", json={"evidence_ids": ["E1"]}).status_code,
                         409)
        api.engine.runs.clear()  # also once it is only on disk
        self.assertEqual(self.client.post(f"/api/runs/{run_id}/approve", json={"evidence_ids": ["E1"]}).status_code,
                         409)
        self.assertEqual(self.client.post("/api/runs/nosuchrun1/approve", json={"evidence_ids": []}).status_code, 404)

    def test_approving_an_unknown_evidence_id_is_refused_and_the_run_still_waits(self):
        run_id = self.start(approve="manual")
        self.wait_for(run_id, ("awaiting_approval",))
        response = self.client.post(f"/api/runs/{run_id}/approve", json={"evidence_ids": ["E1", "nope"]})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get(f"/api/runs/{run_id}").json()["status"], "awaiting_approval")
        self.client.post(f"/api/runs/{run_id}/approve", json={"evidence_ids": ["E1"]})
        self.assertEqual(self.wait_for(run_id, FINAL)["status"], "done")
        self.assertEqual(self.collection.answered_with, ["E1"])

    def test_a_second_approval_is_refused(self):
        run_id = self.start(approve="manual")
        self.wait_for(run_id, ("awaiting_approval",))
        run = api.engine.get(run_id)
        run.decide(["E1"])
        with self.assertRaises(ValueError):
            run.decide(["E2"])
        self.assertEqual(self.wait_for(run_id, FINAL)["approved"], ["E1"])

    def test_auto_runs_refuse_a_manual_decision(self):
        run = runs.Run(scope="s", question="q?", model="m", approve="auto")
        run.status = "awaiting_approval"
        with self.assertRaises(ValueError):
            run.decide(["E1"])

    def test_approval_timeout_cancels_and_a_late_approval_is_refused(self):
        with mock.patch.object(runs, "APPROVAL_TIMEOUT", 0.2):
            run_id = self.start(approve="manual")
            data = self.wait_for(run_id, FINAL)
        self.assertEqual(data["status"], "cancelled")
        self.assertIn("in time", " ".join(data["notes"]))
        self.assertEqual(self.client.post(f"/api/runs/{run_id}/approve", json={"evidence_ids": ["E1"]}).status_code,
                         409)

    def test_no_evidence_is_an_error_run(self):
        self.collection = FakeCollection(rows=[])
        run_id = self.start()
        data = self.wait_for(run_id, FINAL)
        self.assertEqual(data["status"], "error")
        self.assertIn("No evidence", data["error"])

    def test_a_failing_opener_is_an_error_run_with_the_failing_span(self):
        def broken(scope, model):
            raise ValueError("No workspace or dataset named 'x'.")
        api.engine.opener = broken
        run_id = self.start(scope="x")
        data = self.wait_for(run_id, FINAL)
        self.assertEqual(data["status"], "error")
        self.assertIn("No workspace", data["error"])
        failed = [s for s in data["spans"] if s["status"] == "error"]
        self.assertEqual([s["name"] for s in failed], ["open.collection", "question"])
        self.assertFalse(runs.MODEL_LOCK.locked(), "the model lock must be released after a failure")

    def test_a_run_waiting_for_approval_does_not_hold_the_model(self):
        waiting = self.start(approve="manual")
        self.wait_for(waiting, ("awaiting_approval",))
        other = self.start()
        self.assertEqual(self.wait_for(other, FINAL)["status"], "done")
        self.assertEqual(self.client.get(f"/api/runs/{waiting}").json()["status"], "awaiting_approval")

    def test_finished_runs_do_not_keep_their_collection(self):
        run_id = self.start()
        self.wait_for(run_id, FINAL)
        run = api.engine.get(run_id)
        self.assertIsNone(run._collection)
        self.assertEqual(run._rows, [])

    def test_bad_retrieval_settings_are_422(self):
        for retrieval in ({"decompose": "maybe"}, {"rewrite": "always"}, {"lexical": 9}, {"lexical": "high"},
                          {"dense": "no"}, {"nope": 1}, {"rerank": "/somewhere/else"}):
            with self.subTest(retrieval=retrieval):
                response = self.client.post("/api/runs", json={"scope": "mas610", "question": "Who is resident?",
                                                               "retrieval": retrieval})
                self.assertEqual(response.status_code, 422)
        self.assertEqual(api.engine.runs, {})

    def test_good_retrieval_settings_are_used_and_labelled(self):
        run_id = self.start(retrieval={"lexical": 0, "decompose": "rules"})
        data = self.wait_for(run_id, FINAL)
        self.assertEqual(data["status"], "done")
        # Changes are applied on top of MAS610's profile (rarity weighting and synonyms on).
        self.assertEqual(data["retrieval"], "lexical=0 · decompose=rules · +acronym_idf · +synonyms")

    def test_untouched_settings_keep_the_workspace_profile(self):
        """The web app sends {} when nothing changed; MAS610 must then run with its profile, not the defaults."""
        data = self.wait_for(self.start(retrieval={}), FINAL)
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["retrieval"], "lexical=0 · +acronym_idf · +synonyms")

    def test_routing_uses_the_lead_agent_without_a_checkbox(self):
        lead = SimpleNamespace(name="MAS610 lead", keywords=(), tools=())
        steps = [{"tool": "search_documents"}]
        with mock.patch("rag_core.agent.harness.team", return_value=(lead, [])), \
                mock.patch("rag_core.agent.harness.run", return_value=(ROWS[:2], steps)) as agent_run:
            data = self.wait_for(self.start(), FINAL)
        self.assertEqual(data["status"], "done")
        self.assertTrue(data["agent"])
        self.assertEqual(data["agent_steps"], steps)
        agent_run.assert_called_once()
        route = next(s for s in data["spans"] if s["name"] == "route")
        self.assertEqual(route["attrs"]["decision"], "agent")

    def test_no_agents_means_plain_retrieval(self):
        data = self.wait_for(self.start(), FINAL)
        self.assertFalse(data["agent"])
        self.assertEqual(next(s for s in data["spans"] if s["name"] == "route")["attrs"]["decision"],
                         "plain retrieval")

    def test_agent_false_forces_plain_retrieval(self):
        lead = SimpleNamespace(name="MAS610 lead", keywords=(), tools=())
        with mock.patch("rag_core.agent.harness.team", return_value=(lead, [])), \
                mock.patch("rag_core.agent.harness.run") as agent_run:
            data = self.wait_for(self.start(agent=False), FINAL)
        self.assertFalse(data["agent"])
        agent_run.assert_not_called()

    def test_judge_runs_only_when_asked(self):
        score = {"overall": "supported", "correctness": 5, "groundedness": 4, "citation_support": 5}
        with mock.patch("rag_core.catalog.authorize"), \
                mock.patch("rag_core.judging.llm_as_judge.LLMAsJudge") as judge:
            judge.return_value.evaluate.return_value = score
            context = {"relevant": [1], "precision": 0.5, "first_relevant": 1, "sufficient": "partly", "reason": "r"}
            judge.return_value.rate_context.return_value = context
            without = self.wait_for(self.start(), FINAL)
            judged = self.wait_for(self.start(judge="disk:judge"), FINAL)
        self.assertIsNone(without["judgment"])
        self.assertFalse(any(s["name"] == "judge" for s in without["spans"]))
        self.assertEqual(judged["judgment"], {**score, "context": context})
        span = next(s for s in judged["spans"] if s["name"] == "judge")
        self.assertEqual((span["kind"], span["attrs"]["groundedness"], span["attrs"]["context_precision"]),
                         ("model", 4, 0.5))
        self.assertEqual({s["name"] for s in judged["spans"]} & {"judge.answer", "judge.context"},
                         {"judge.answer", "judge.context"})
        judge.assert_called_once_with("disk:judge")

    def test_a_failing_judge_keeps_the_answer(self):
        with mock.patch("rag_core.catalog.authorize"), \
                mock.patch("rag_core.judging.llm_as_judge.LLMAsJudge", side_effect=RuntimeError("no model")):
            data = self.wait_for(self.start(judge="disk:judge"), FINAL)
        self.assertEqual(data["status"], "done")
        self.assertTrue(data["answer"])
        self.assertIsNone(data["judgment"])
        self.assertTrue(any("Judge unavailable" in n for n in data["notes"]))

    def test_an_unknown_judge_is_422(self):
        response = self.client.post("/api/runs", json={"scope": "mas610", "question": "Who is resident?",
                                                       "judge": "disk:nope"})
        self.assertEqual(response.status_code, 422)

    def test_a_follow_up_is_rewritten_with_the_history_then_searched(self):
        asked = []
        self.collection.generator = SimpleNamespace(complete=lambda prompt: asked.append(prompt) or
                                                    "What is the deadline for MAS 610 quarterly returns?")
        original = self.collection.retrieve
        self.collection.retrieve = lambda question, limit: asked.append(question) or original(question, limit)
        history = [{"question": "When are MAS 610 returns due?", "answer": "Monthly by the 15th [faq.md::Q1]."}]
        data = self.wait_for(self.start(question="and the quarterly ones?", history=history, conversation="c1"),
                             FINAL)
        self.assertEqual(data["standalone"], "What is the deadline for MAS 610 quarterly returns?")
        self.assertIn("When are MAS 610 returns due?", asked[0])
        self.assertNotIn("[faq.md::Q1]", asked[0])  # citations are not sent to the rewrite
        self.assertEqual(asked[1], data["standalone"])
        self.assertEqual((data["conversation"], data["history_turns"]), ("c1", 1))
        step = next(s for s in data["spans"] if s["name"] == "chat.rewrite")
        self.assertTrue(step["attrs"]["changed"])

    def test_an_echoed_follow_up_that_leans_back_gets_the_last_question(self):
        self.collection.generator = SimpleNamespace(complete=lambda prompt: "And in Singapore dollars only?")
        history = [{"question": "What makes up B2_2_I!J9?", "answer": "76 S$'000 [x::y]"}]
        data = self.wait_for(self.start(question="And in Singapore dollars only?", history=history), FINAL)
        self.assertEqual(data["standalone"], "What makes up B2_2_I!J9: And in Singapore dollars only?")
        step = next(s for s in data["spans"] if s["name"] == "chat.rewrite")
        self.assertTrue(step["attrs"]["fallback"])

    def test_an_echoed_follow_up_that_stands_alone_is_kept(self):
        self.collection.generator = SimpleNamespace(complete=lambda prompt: "Question: Which report has the most cells?")
        history = [{"question": "When are returns due?", "answer": "10 days"}]
        data = self.wait_for(self.start(question="Which report has the most cells?", history=history), FINAL)
        self.assertEqual(data["standalone"], "")

    def test_a_follow_up_keeps_the_assistants_of_the_question_it_follows(self):
        lead = SimpleNamespace(name="Lead", keywords=(), tools=())
        explainer = SimpleNamespace(name="Cell explainer", keywords=("makes up",), tools=())
        self.collection.generator = SimpleNamespace(complete=lambda prompt: "What are SGD deposits of residents in B2?")
        history = [{"question": "What makes up fixed deposits in B2?", "answer": "76"}]
        with mock.patch("rag_core.agent.harness.team", return_value=(lead, [explainer])), \
                mock.patch("rag_core.agent.harness.run", return_value=(ROWS[:2], [])) as agent_run:
            data = self.wait_for(self.start(question="And in SGD only?", history=history), FINAL)
        self.assertEqual(agent_run.call_args.args[3], (explainer,))  # invoked assistants
        step = next(s for s in data["spans"] if s["name"] == "route")
        self.assertEqual(step["attrs"]["kept_from_conversation"], ["Cell explainer"])

    def test_a_first_question_is_not_rewritten(self):
        data = self.wait_for(self.start(), FINAL)
        self.assertEqual(data["standalone"], "")
        self.assertFalse(any(s["name"] == "chat.rewrite" for s in data["spans"]))

    def test_a_failing_rewrite_searches_the_follow_up_as_asked(self):
        def broken(prompt):
            raise RuntimeError("model busy")
        self.collection.generator = SimpleNamespace(complete=broken)
        data = self.wait_for(self.start(question="and SGD?", history=[{"question": "J9?", "answer": "76"}]), FINAL)
        self.assertEqual((data["status"], data["standalone"]), ("done", ""))
        self.assertTrue(any("searched as asked" in n for n in data["notes"]))

    def test_synthetic_evidence_always_carries_the_warning(self):
        rows = [dict(ROWS[0], text="J9 = 76 S$'000 (synthetic data, draft metric)")] + [dict(r) for r in ROWS[1:]]
        self.collection.rows = rows
        data = self.wait_for(self.start(), FINAL)
        self.assertIn(runs.SYNTHETIC_NOTE, data["notes"])
        self.collection.rows = ROWS
        self.assertNotIn(runs.SYNTHETIC_NOTE, self.wait_for(self.start(), FINAL)["notes"])

    def test_other_bad_requests_are_422(self):
        for body in ({"scope": "mas610", "question": "x"}, {"scope": "mas610", "question": "ok?", "limit": 50},
                     {"scope": "mas610", "question": "ok?", "approve": "maybe"}, {"question": "ok?"}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post("/api/runs", json=body).status_code, 422)


class Events(ServerCase):
    def assert_well_formed(self, events):
        self.assertEqual([e["seq"] for e in events], list(range(events[0]["seq"], events[0]["seq"] + len(events))))
        self.assertEqual(events[-1]["event"], "done")
        self.assertEqual(sum(e["event"] == "done" for e in events), 1)
        open_spans = set()
        for e in events:
            self.assertIn(e["event"], ("span.start", "span.end", "status", "checkpoint", "result", "error", "done"))
            if e["event"] == "span.start":
                if e["span"]["parent"]:
                    self.assertIn(e["span"]["parent"], open_spans, "a child starts inside its parent")
                open_spans.add(e["span"]["id"])
            elif e["event"] == "span.end":
                self.assertIn(e["span"]["id"], open_spans)
                open_spans.discard(e["span"]["id"])
                self.assertEqual(set(e["span"]), {"id", "name", "kind", "parent", "start", "end", "ms", "status",
                                                  "attrs", "error"})
        self.assertEqual(open_spans, set())

    def test_stream_of_a_finished_live_run_is_in_seq_order_and_ends_with_done(self):
        run_id = self.start()
        self.wait_for(run_id, FINAL)
        with self.client.stream("GET", f"/api/runs/{run_id}/events") as response:
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
            events = sse_events(response)
        self.assertEqual(events[0]["seq"], 0)
        self.assert_well_formed(events)
        kinds = [e["event"] for e in events]
        statuses = [e["status"] for e in events if e["event"] == "status"]
        self.assertEqual(statuses, ["retrieving", "awaiting_approval", "generating", "done"])
        self.assertLess(kinds.index("checkpoint"), kinds.index("result"))
        self.assertEqual(events[kinds.index("result")]["citations"], ["guide.md::line=3"])

    def test_stream_follows_a_live_run_through_approval(self):
        run_id = self.start(approve="manual")
        self.wait_for(run_id, ("awaiting_approval",))
        got = {}

        def listen():
            with self.client.stream("GET", f"/api/runs/{run_id}/events") as response:
                got["events"] = sse_events(response)

        reader = threading.Thread(target=listen, daemon=True)
        reader.start()
        time.sleep(0.3)
        self.client.post(f"/api/runs/{run_id}/approve", json={"evidence_ids": ["E1"]})
        reader.join(10)
        self.assertFalse(reader.is_alive(), "the stream must end after done")
        events = got["events"]
        self.assert_well_formed(events)
        self.assertEqual(events[-1]["run"]["status"], "done")
        self.assertIn("result", [e["event"] for e in events])

    def test_after_and_last_event_id_skip_seen_events(self):
        run_id = self.start()
        self.wait_for(run_id, FINAL)
        with self.client.stream("GET", f"/api/runs/{run_id}/events", params={"after": 3}) as response:
            self.assertEqual(sse_events(response)[0]["seq"], 4)
        with self.client.stream("GET", f"/api/runs/{run_id}/events", headers={"Last-Event-ID": "5"}) as response:
            self.assertEqual(sse_events(response)[0]["seq"], 6)

    def test_saved_run_is_readable_and_replayable_after_restart(self):
        run_id = self.start()
        live = self.wait_for(run_id, FINAL)
        with self.client.stream("GET", f"/api/runs/{run_id}/events") as response:
            live_events = sse_events(response)
        api.engine.runs.clear()  # a restart: nothing in memory
        saved = self.client.get(f"/api/runs/{run_id}")
        self.assertEqual(saved.status_code, 200)
        saved = saved.json()
        for key in ("status", "answer", "citations", "approved", "evidence", "spans", "totals", "question"):
            self.assertEqual(saved[key], live[key], key)
        self.assertIn(run_id, [r["id"] for r in self.client.get("/api/runs").json()])
        self.assertTrue(os.path.isfile(os.path.join(self.tmp.name, "runs", f"{run_id}.json")))

        with self.client.stream("GET", f"/api/runs/{run_id}/events") as response:
            self.assertEqual(response.status_code, 200)
            replayed = sse_events(response)
        self.assertEqual(replayed[0]["seq"], 0)
        self.assert_well_formed(replayed)
        self.assertTrue(replayed[-1]["replay"])
        self.assertEqual(replayed[-1]["run"]["status"], "done")
        ends = lambda evs: sorted(e["span"]["id"] for e in evs if e["event"] == "span.end")
        self.assertEqual(ends(replayed), ends(live_events))
        kinds = [e["event"] for e in replayed]
        self.assertIn("checkpoint", kinds)
        result = replayed[kinds.index("result")]
        self.assertEqual((result["answer"], result["citations"], result["status"]),
                         (live["answer"], live["citations"], "generated"))
        self.assertEqual(replayed[-2], {"event": "status", "status": "done", "seq": len(replayed) - 2})

    def test_replay_of_an_error_run_ends_with_error_then_done(self):
        self.collection = FakeCollection(rows=[])
        run_id = self.start()
        self.wait_for(run_id, FINAL)
        api.engine.runs.clear()
        with self.client.stream("GET", f"/api/runs/{run_id}/events") as response:
            events = sse_events(response)
        self.assert_well_formed(events)
        self.assertEqual([e["event"] for e in events[-3:]], ["error", "status", "done"])

    def test_unknown_runs_are_404(self):
        for path in ("/api/runs/nosuchrun1", "/api/runs/nosuchrun1/events", "/api/runs/..%2F..%2Fetc/events"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_runs_list_is_newest_first(self):
        first = self.start()
        self.wait_for(first, FINAL)
        second = self.start()
        self.wait_for(second, FINAL)
        ids = [r["id"] for r in self.client.get("/api/runs").json()]
        self.assertEqual(ids[:2], [second, first])


class Design(ServerCase):
    def test_lists_only_the_whitelist(self):
        docs = self.client.get("/api/design").json()
        paths = {d["path"] for d in docs}
        for path in ("plan.md", "spec.md", "docs/MAS610_CELL_AGENT.md"):
            self.assertIn(path, paths)
        allowed = set(api.DESIGN_DOCS)
        for path in paths:
            self.assertTrue(path in allowed or (path.startswith("docs/experiments/") and path.endswith(".md")), path)
        self.assertTrue(all(d["title"] for d in docs))

    def test_one_document(self):
        doc = self.client.get("/api/design/spec").json()
        self.assertEqual(doc["name"], "spec")
        self.assertTrue(doc["title"].startswith("Knowledge Compass"))
        self.assertIn("## 7. API", doc["markdown"])

    def test_experiment_reports_are_included(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "2030-01-01-test.md"), "w", encoding="utf-8") as fh:
                fh.write("# A test report\n\nbody\n")
            with open(os.path.join(folder, "secret.txt"), "w", encoding="utf-8") as fh:
                fh.write("no")
            from pathlib import Path
            with mock.patch.object(api, "EXPERIMENTS", Path(folder)), mock.patch.object(api, "ROOT", Path(folder).parent):
                names = {d["name"]: d for d in self.client.get("/api/design").json()}
                self.assertEqual(names["2030-01-01-test"]["title"], "A test report")
                self.assertEqual(names["2030-01-01-test"]["group"], "experiments")
                self.assertNotIn("secret", names)
                self.assertEqual(self.client.get("/api/design/2030-01-01-test").json()["markdown"],
                                 "# A test report\n\nbody\n")

    def test_anything_else_is_404(self):
        for name in ("USER_GUIDE", "DEVELOPER_NOTES", "SPECIFICATION", "..", "..%2F.env", ".env", "%2e%2e%2fplan", "docs%2FREADME",
                     "plan.md", "secret"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(f"/api/design/{name}").status_code, 404)


class Catalog(ServerCase):
    def test_health(self):
        data = self.client.get("/api/health").json()
        self.assertTrue(data["ok"])
        self.assertIn("models_loaded", data)

    def test_workspaces_and_datasets(self):
        datasets = {"mas610": SimpleNamespace(members=[1, 2, 3]), "acme": SimpleNamespace(members=[1])}
        lead = SimpleNamespace(name="MAS610 lead")
        helper = SimpleNamespace(name="Cell explainer")
        with mock.patch("rag_core.datasets.saved_datasets", return_value=datasets), \
                mock.patch("rag_core.workspaces.saved_workspaces",
                           return_value={"Regulatory": ["mas610", "gone"]}), \
                mock.patch("rag_core.workspaces.open_workspaces", return_value={}), \
                mock.patch("rag_core.agent.harness.team", return_value=(lead, [helper])):
            data = self.client.get("/api/workspaces").json()
        workspace = data[0]
        self.assertEqual((workspace["name"], workspace["kind"], workspace["ready"]), ("Regulatory", "workspace", False))
        self.assertEqual(workspace["missing"], ["gone"])
        self.assertEqual((workspace["agent"], workspace["assistants"]), ("MAS610 lead", ["Cell explainer"]))
        self.assertEqual({d["name"]: d["sources"] for d in data[1:]}, {"mas610": 3, "acme": 1})

    def test_models(self):
        with mock.patch("rag_core.catalog.candidates", return_value=["disk:small", "claude:sonnet"]) as candidates, \
                mock.patch.dict("rag_core.catalog.DEFAULTS", {"answer": "disk:small"}), \
                mock.patch("rag_core.local_models.model_name", side_effect=lambda k: k.upper()), \
                mock.patch("rag_core.local_models.ready", return_value=False):
            data = self.client.get("/api/models", params={"scope": "mas610"}).json()
        self.assertEqual([c.args for c in candidates.call_args_list], [("answer", "mas610"), ("judge", "mas610")])
        self.assertEqual([j["key"] for j in data["judges"]], ["disk:small", "claude:sonnet"])
        self.assertEqual(data["default"], "disk:small")
        self.assertEqual(data["models"], [
            {"key": "disk:small", "name": "DISK:SMALL", "ready": False, "online": False},
            {"key": "claude:sonnet", "name": "CLAUDE:SONNET", "ready": True, "online": True}])

    def test_retrieval_settings(self):
        data = self.client.get("/api/settings/retrieval").json()
        self.assertEqual(data["decompose"], ["off", "rules", "llm"])
        self.assertIn("lexical", data["defaults"])
        self.assertIn("reranker", data)
        self.assertEqual(data["source"], "defaults")

    def test_retrieval_settings_for_a_workspace_with_a_profile(self):
        data = self.client.get("/api/settings/retrieval", params={"scope": "MAS610"}).json()
        self.assertEqual(data["source"], "dataset profile")
        self.assertEqual((data["defaults"]["lexical"], data["defaults"]["acronym_idf"], data["defaults"]["synonyms"]),
                         (0.0, True, True))

    def test_unknown_api_paths_are_404_not_the_web_app(self):
        self.assertEqual(self.client.get("/api/nothing-here").status_code, 404)


if __name__ == "__main__":
    unittest.main()
