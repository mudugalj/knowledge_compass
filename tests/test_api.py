"""The Flask API with a fake project: no model, no index."""

import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from backend import app as api
from backend import runs
from rag import tracing


class Reply:
    """A Flask response with the few names the tests use."""

    def __init__(self, response):
        self.raw, self.status_code, self.headers = response, response.status_code, response.headers

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.raw.close()

    @property
    def text(self):
        return self.raw.get_data(as_text=True)

    def json(self):
        return self.raw.get_json()

    def iter_lines(self):
        return self.text.splitlines()


class Client:
    def __getattr__(self, method):
        return lambda path, params=None, **kw: Reply(api.app.test_client().open(path, method=method.upper(), query_string=params, **kw))

    def stream(self, method, path, **kw):
        return getattr(self, method.lower())(path, **kw)


ROWS = [
    {"evidence_id": f"E{i}", "location": f"guide.md::line={i}", "source_file": "guide.md",
     "text": f"Passage {i}: residents are persons who live in Singapore.", "score": 0.9 - i / 10,
     "metadata": {"operation": ""}, "source_connector": "markdown", "chunking_strategy": "fixed"}
    for i in range(1, 5)
]
FINAL = ("done", "error", "cancelled")


class FakeCollection:
    sources = ["guide.md", "faq.md"]
    indexes = ["guide.md"]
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

    def answer(self, question, rows):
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
        self.client = Client()

    def tearDown(self):
        for run in api.engine.snapshot():  # release any run still waiting for a person
            try:
                run.decide([])
            except ValueError:
                pass
        for run in api.engine.snapshot():
            self.wait_for(run.id, FINAL)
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



    def test_judge_runs_only_when_asked(self):
        score = {"overall": "supported", "correctness": 5, "groundedness": 4, "citation_support": 5}
        with mock.patch.object(api, "authorize"), \
                mock.patch.object(runs, "Judge") as judge:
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
        with mock.patch.object(api, "authorize"), \
                mock.patch.object(runs, "Judge", side_effect=RuntimeError("no model")):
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


class DataApi(ServerCase):
    """Scan, build and delete over HTTP, with a stub embedder."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("rag.ingest.ready", return_value=True))
        self.enterContext(mock.patch("rag.index.embed", return_value=[1.0, 0.0]))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.folder / "a.md").write_text("# Rules\nPay in 14 days.\n")
        (self.folder / "t.csv").write_text("x\n1\n")

    def build(self, name="demo", **choices):
        response = self.client.post("/api/build", json={"folder": str(self.folder), "name": name, "choices": choices})
        self.assertEqual(response.status_code, 202, response.text)
        deadline = time.time() + 10
        while (state := self.client.get("/api/build").json())["status"] == "running" and time.time() < deadline:
            time.sleep(0.01)
        return state

    def test_scan_build_list_and_delete(self):
        scan = self.client.post("/api/scan", json={"folder": str(self.folder)}).json()
        self.assertEqual([f["label"] for f in scan["files"]], ["a.md", "t.csv"])
        state = self.build(**{"t.csv": {"use": "database"}})
        self.assertEqual((state["status"], [r["status"] for r in state["results"]]), ("done", ["ready", "ready"]))
        project = self.client.get("/api/projects").json()[0]
        self.assertEqual((project["name"], project["ready"], project["files"]), ("demo", True, 2))
        self.assertEqual(self.client.post("/api/workspaces", json={"name": "all", "datasets": ["demo"]}).status_code, 200)
        self.assertEqual([p["kind"] for p in self.client.get("/api/projects").json()], ["workspace", "dataset"])
        for name in ("all", "demo"):
            self.assertEqual(self.client.delete(f"/api/projects/{name}").status_code, 200)
        self.assertEqual(self.client.get("/api/projects").json(), [])
        self.assertEqual(self.client.delete("/api/projects/demo").status_code, 404)

    def test_a_changed_file_is_reported(self):
        self.build()
        (self.folder / "t.csv").unlink()
        project = self.client.get("/api/projects").json()[0]
        self.assertFalse(project["ready"])
        self.assertIn("t.csv: file not found", project["issues"])

    def test_bad_requests_are_explained(self):
        for path, sent in (("/api/scan", {"folder": "/no/such/folder"}), ("/api/scan", {}),
                           ("/api/build", {"folder": str(self.folder), "name": ""}),
                           ("/api/build", {"folder": str(self.folder), "name": "x", "choices": {"a.md": {"use": "database"}}}),
                           ("/api/build", {"folder": str(self.folder), "name": "x", "choices": {"a.md": "skip"}}),
                           ("/api/workspaces", {"name": "x", "datasets": ["nope"]})):
            with self.subTest(path=path, sent=sent):
                response = self.client.post(path, json=sent)
                self.assertEqual(response.status_code, 422)
                self.assertTrue(response.json()["detail"])

    def test_only_one_build_at_a_time(self):
        with api.builder.lock:
            response = self.client.post("/api/build", json={"folder": str(self.folder), "name": "x"})
        self.assertEqual(response.status_code, 409)


class Catalog(ServerCase):
    def test_health_models_and_settings(self):
        self.assertTrue(self.client.get("/api/health").json()["ok"])
        models = self.client.get("/api/models").json()
        self.assertIn(models["default"], [m["key"] for m in models["models"]])
        self.assertEqual(self.client.get("/api/settings/retrieval", params={"scope": "anything"}).json()["source"], "defaults")
        self.assertEqual(self.client.get("/api/settings/retrieval", params={"scope": "MAS610"}).json()["source"], "project profile")

    def test_documents_are_listed_and_nothing_else_is_readable(self):
        docs = self.client.get("/api/docs").json()
        self.assertEqual(docs[0]["name"], "LAB")
        self.assertIn("# ", self.client.get("/api/docs/README").json()["markdown"])
        for name in ("..", "..%2F.env", ".env", "docs%2FLAB", "LAB.md"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(f"/api/docs/{name}").status_code, 404)

    def test_other_host_names_are_refused(self):
        self.assertEqual(self.client.get("/api/health", headers={"Host": "evil.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/health", headers={"Host": "127.0.0.1:8010"}).status_code, 200)

    def test_a_form_post_from_another_site_is_refused(self):
        self.assertEqual(self.client.post("/api/scan", data='{"folder": "/"}', content_type="text/plain").status_code, 415)

    def test_unknown_endpoints_are_json_404(self):
        self.assertIn("detail", self.client.get("/api/nope").json())


if __name__ == "__main__":
    unittest.main()
