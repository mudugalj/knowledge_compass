"""One question = one run: retrieve, stop at the approval checkpoint, generate, check, save.

Every step is a tracing span; each start and end is appended to `run.events`, which the API streams to the
browser. A run is saved as JSON in .rag/runs/ when it ends, so it can be reviewed later and replayed through the
same event stream (`replay`).

Event shapes (every event also carries `seq`, its position in the run's stream):

    {"event": "span.start" | "span.end", "span": {id, name, kind, parent, start, end, ms, status, attrs, error}}
    {"event": "status", "status": "retrieving" | "awaiting_approval" | "generating" | "done" | "error" | "cancelled"}
    {"event": "checkpoint", "name": "evidence", "mode": "manual" | "auto", "evidence": [card, ...]}
    {"event": "result", "answer": str, "citations": [str], "flags": [str], "status": str}
    {"event": "error", "message": str}
    {"event": "done", "run": summary}            # always the last event
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
import json
from pathlib import Path
import re
import threading
import time
import uuid

from rag_core import tracing
from contextlib import nullcontext

from rag_core.retrieval.settings import Settings, for_scope, using

STATES = ("queued", "retrieving", "awaiting_approval", "generating", "judging", "done", "error", "cancelled")
HISTORY_TURNS = 4  # earlier turns the follow-up rewrite sees
SYNTHETIC = re.compile(r"\bsynthetic\b", re.I)
SYNTHETIC_NOTE = ("Figures in this answer come from synthetic development data and a draft metric: "
                  "they are for testing the method, not for reporting.")
REWRITE = """Turn the follow-up in a chat about MAS Notice 610 into one complete question that can be searched on its own.
Rules:
- Resolve words that point back to the conversation (and, also, that, it, this cell, only, instead, what about)
  using the earlier turns: name the report, cell, product or rule they refer to.
- Keep report codes, cell ids, table names, dates and numbers exactly as written.
- Only if the follow-up needs nothing from the conversation, copy it unchanged.
- Reply with the question only, on one line.

Example
Earlier: Q: What is reported in B1!C29? A: Loans to resident non-bank customers.
Follow-up: and for non-residents?
Question: What is reported in B1 for loans to non-resident non-bank customers?

Example
Earlier: Q: When must monthly MAS 610 returns be submitted? A: No later than 10 days after month end.
Follow-up: Which report has the most cells?
Question: Which report has the most cells?

Earlier:
{history}
Follow-up: {question}
Question:"""
# A follow-up that plainly leans on the conversation; if the model echoes one of these, add the context ourselves.
LEANS_BACK = re.compile(r"^\s*(and|also|but|what about|how about|only|instead|same|that|this|it|those|these)\b", re.I)
FINAL = ("done", "error", "cancelled")
APPROVAL_TIMEOUT = 30 * 60  # seconds a run waits for a person before it is cancelled
TEXT_LIMIT = 1500
KEEP_IN_MEMORY = 50  # finished runs kept in memory; older ones are read back from disk
CITATION = re.compile(r"\[([^\[\]\n]+?::[^\[\]\n]+?)\]")
RUN_ID = re.compile(r"[\w-]{6,60}")

# Local models share memory and the GGUF engine is not re-entrant: model work runs one run at a time.
MODEL_LOCK = threading.Lock()


def runs_dir() -> Path:
    from rag_core.datasets import index_dir
    return index_dir() / "runs"


def card(row: dict) -> dict:
    """What the browser needs to show one evidence row."""
    meta = row.get("metadata") or {}
    kind = {"sql": "sql", "cell": "cell"}.get(meta.get("operation", ""), "")
    if not kind:
        kind = "impact" if str(row.get("chunk_id", "")).startswith("impact:") else (
            "table" if row.get("source_connector") in {"sql_table", "csv_large"} else "passage")
    text = row.get("text", "")
    return {"id": row.get("evidence_id") or row["location"], "location": row["location"],
            "source": row.get("source_file", ""), "page": row.get("page"), "kind": kind,
            "text": text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT] + "…",
            "score": _num(row.get("score")), "semantic": _num(row.get("semantic")),
            "lexical": _num(row.get("lexical")), "acronym": _num(row.get("acronym")),
            "rerank": _num(row.get("rerank")), "matched_query": row.get("matched_query", ""),
            "sql": meta.get("sql", ""), "chunking": row.get("chunking_strategy", "")}


def _num(value):
    try:
        return None if value is None else round(float(value), 4)
    except (TypeError, ValueError):
        return None


def resolved(scope: str, retrieval: dict | None) -> Settings:
    """The workspace's profile (retrieval_profiles.json) with the caller's changes on top.

    The web app sends only what the person changed, so an untouched panel keeps e.g. MAS610's BM25-off profile."""
    return Settings.from_dict({**for_scope(scope).as_dict(), **(retrieval or {})})


def _label(retrieval: dict | None, scope: str = "") -> str:
    try:
        return resolved(scope, retrieval).label()
    except (TypeError, ValueError):
        return "invalid"


@dataclass
class Run:
    scope: str
    question: str
    model: str
    limit: int = 6
    agent: bool | None = None  # None: routing decides; after routing, whether an agent ran
    approve: str = "manual"  # or "auto"
    retrieval: dict = field(default_factory=dict)
    judge: str = ""  # a judge model key, only when the person asked for a judge
    judgment: dict | None = None
    conversation: str = ""  # chat id: runs of one conversation share it
    history: list = field(default_factory=list)  # earlier turns [{question, answer}], oldest first
    standalone: str = ""  # a follow-up rewritten to stand alone; what was searched and answered
    id: str = field(default_factory=lambda: time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
    created: float = field(default_factory=time.time)
    status: str = "queued"
    events: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    approved: list | None = None
    answer: str = ""
    answer_status: str = ""
    citations: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    agent_steps: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    error: str = ""
    notes: list = field(default_factory=list)
    finished: float | None = None

    def __post_init__(self):
        self._rows: list[dict] = []
        self._collection = None
        self._decision = threading.Event()
        self._lock = threading.Lock()
        self._saved = False  # True once the run is finished and on disk (only then may it leave memory)

    # ---- events -------------------------------------------------------------------------------------------
    def push(self, event: dict) -> None:
        with self._lock:
            self.events.append({**event, "seq": len(self.events)})

    def set_status(self, status: str) -> None:
        self.status = status
        self.push({"event": "status", "status": status})

    # ---- checkpoint ---------------------------------------------------------------------------------------
    def decide(self, evidence_ids: list[str] | None) -> None:
        """A person approves these evidence ids (None or empty = cancel).

        ValueError: the run is not waiting for a person (409). LookupError: an id is not offered evidence (422)."""
        with self._lock:
            if self.approve == "auto":
                raise ValueError("This run approves its evidence automatically.")
            if self.status != "awaiting_approval" or self._decision.is_set():
                raise ValueError("This run is not waiting for approval.")
            offered = {e["id"] for e in self.evidence}
            unknown = [i for i in evidence_ids or [] if i not in offered]
            if unknown:
                raise LookupError(f"Not evidence of this run: {', '.join(map(str, unknown[:5]))}.")
            self.approved = list(dict.fromkeys(evidence_ids or []))
            self._decision.set()

    def _wait_for_decision(self, timeout: float) -> bool:
        """Block until a person decides; on timeout close the checkpoint so a late approval is refused."""
        if self._decision.wait(timeout):
            return True
        with self._lock:
            if self._decision.is_set():  # decided in the instant the wait gave up
                return True
            self.approved = []
            self._decision.set()
            return False

    # ---- views --------------------------------------------------------------------------------------------
    @property
    def query(self) -> str:
        """What is searched and answered: the follow-up rewritten to stand alone, or the question as asked."""
        return self.standalone or self.question

    def summary(self) -> dict:
        return {"id": self.id, "scope": self.scope, "question": self.question, "model": self.model,
                "status": self.status, "created": self.created, "agent": self.agent,
                "retrieval": _label(self.retrieval, self.scope), "totals": self.totals,
                "conversation": self.conversation}

    def as_dict(self) -> dict:
        with self._lock:
            events = list(self.events)
        spans = [e["span"] for e in events if e.get("event") == "span.end"]
        return {**self.summary(), "limit": self.limit, "approve": self.approve, "retrieval_settings": self.retrieval,
                "judge": self.judge, "judgment": self.judgment, "standalone": self.standalone,
                "history_turns": len(self.history),
                "evidence": self.evidence, "approved": self.approved, "answer": self.answer,
                "answer_status": self.answer_status, "citations": self.citations, "flags": self.flags,
                "agent_steps": self.agent_steps, "error": self.error, "notes": self.notes,
                "finished": self.finished, "spans": spans}

    def save(self) -> Path:
        folder = runs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{self.id}.json"
        tmp = path.with_suffix(".json.tmp")  # write then rename: a reader never sees half a file
        tmp.write_text(json.dumps(self.as_dict(), ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        tmp.replace(path)
        return path


class Engine:
    """Opens collections through `opener` and runs questions in worker threads."""

    def __init__(self, opener):
        self.opener = opener  # (scope, model) -> RAGCollection
        self.runs: dict[str, Run] = {}
        self._lock = threading.Lock()

    def start(self, run: Run) -> Run:
        with self._lock:
            self.runs[run.id] = run
            self._prune()
        threading.Thread(target=self._work, args=(run,), daemon=True, name=f"run-{run.id}").start()
        return run

    def get(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)

    def snapshot(self) -> list[Run]:
        with self._lock:
            return list(self.runs.values())

    def _prune(self) -> None:
        """Drop the oldest finished, saved runs beyond KEEP_IN_MEMORY (they stay readable from disk)."""
        finished = [r for r in self.runs.values() if r._saved]
        for old in sorted(finished, key=lambda r: r.created)[:max(0, len(finished) - KEEP_IN_MEMORY)]:
            self.runs.pop(old.id, None)

    def _work(self, run: Run) -> None:
        trace = None
        try:
            settings = resolved(run.scope, run.retrieval)
            # Nothing changed: let each collection apply its own profile, so the trace says "dataset profile".
            chosen = using(settings) if run.retrieval else nullcontext()
            with tracing.run("question", listeners=[run.push], question=run.question, scope=run.scope,
                             model=run.model, retrieval=settings.label(), agent=run.agent) as trace:
                with chosen:
                    self._retrieve(run)
                    self._checkpoint(run)
                    if run.status != "cancelled":
                        self._generate(run)
            if run.status != "cancelled":
                run.set_status("done")
        except Exception as exc:  # the trace already holds the failing step
            run.error = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"[:400]
            run.push({"event": "error", "message": run.error})
            run.set_status("error")
        finally:
            if trace is not None:
                run.totals = trace.totals()
            run.finished = time.time()
            run._collection, run._rows = None, []  # do not pin a collection (and its vectors) to an old run
            try:
                run.save()
            except (OSError, TypeError, ValueError) as exc:
                run.notes.append(f"The run could not be saved: {exc}")
            else:
                run._saved = True
            run.push({"event": "done", "run": run.summary()})  # last: a client that sees it can read the saved run

    @staticmethod
    def _take_model_lock(step) -> None:
        """Wait for the shared model; the span records whether this run had to queue and for how long."""
        if MODEL_LOCK.acquire(blocking=False):
            step.set(skipped=True, queued=False)
            return
        began = time.time()
        step.set(queued=True)
        MODEL_LOCK.acquire()
        step.set(waited_ms=round((time.time() - began) * 1000, 1))

    def _retrieve(self, run: Run) -> None:
        run.set_status("retrieving")
        with tracing.span("wait.model", "check") as wait:
            self._take_model_lock(wait)
        try:
            with tracing.span("open.collection", "store", scope=run.scope) as step:
                collection = self.opener(run.scope, run.model)
                step.set(sources=len(collection.sources), passages_sources=len(collection.pipelines),
                         tables=len(collection.big))
            run._collection = collection
            run.standalone = self._standalone(run, collection)
            way = self._route(run)
            rows = self._agent(run, collection, *way) if run.agent else collection.retrieve(run.query, run.limit)
        finally:
            MODEL_LOCK.release()
        run._rows = list(rows or [])
        run.evidence = [card(r) for r in run._rows]
        if not run._rows:
            raise ValueError("No evidence found. Rephrase the question or check the workspace.")

    @staticmethod
    def _standalone(run: Run, collection) -> str:
        """A chat follow-up ("and for SGD?") is rewritten with the earlier turns, then searched and answered."""
        if not run.history:
            return ""
        turns = run.history[-HISTORY_TURNS:]
        with tracing.span("chat.rewrite", "model", turns=len(turns)) as step:
            complete = getattr(getattr(collection, "generator", None), "complete", None)
            if complete is None:
                step.set(skipped=True, reason="This model cannot rewrite questions.")
                return ""
            history = "\n".join(f"Q: {t['question']}\nA: {CITATION.sub('', t.get('answer', ''))[:600]}" for t in turns)
            try:
                reply = complete(REWRITE.format(history=history, question=run.question))
            except Exception as exc:  # the follow-up is still searched as asked
                step.set(error=f"{type(exc).__name__}: {exc}"[:300])
                run.notes.append("The follow-up could not be rewritten; it was searched as asked.")
                return ""
            line = next((x.strip().strip('"') for x in str(reply).splitlines() if x.strip()), "")[:500]
            line = re.sub(r"^(question|rewritten question)\s*:\s*", "", line, flags=re.I)
            standalone = line if len(line) >= 3 and line.casefold() != run.question.strip().casefold() else ""
            fallback = not standalone and (LEANS_BACK.search(run.question) or len(run.question.split()) <= 4)
            if fallback:  # the model echoed a follow-up that cannot stand alone: search it with the last question
                standalone = f"{turns[-1]['question'].rstrip(' ?')}: {run.question.strip()}"
            step.set(standalone=standalone or run.question, changed=bool(standalone), reply=str(reply)[:300],
                     fallback=bool(fallback))
            return standalone

    @staticmethod
    def _route(run: Run):
        """Agents are not picked by hand: as on the Streamlit Ask page, the question decides which take part.

        A workspace with a lead agent always uses it; one with only assistants uses them when the question has
        one of their keywords. `agent=False` in the request forces plain retrieval."""
        from rag_core.agent.harness import route, team
        lead, assistants = team(run.scope)
        with tracing.span("route", "check", lead=lead.name if lead else "",
                          assistants=[a.name for a in assistants]) as step:
            way = route(run.query, lead, assistants, ()) if (lead or assistants) else None
            kept = []
            if way and run.standalone and run.history:
                # A follow-up keeps the assistants that answered the question it follows ("and in SGD only?").
                for turn in run.history[-HISTORY_TURNS:]:
                    prior = route(turn["question"], lead, assistants, ())
                    kept += [a for a in prior.invoked if a not in way.invoked and a not in kept]
                if kept:
                    way = replace(way, invoked=tuple(way.invoked) + tuple(kept))
            wanted = bool(way) and bool(lead or way.invoked or way.spec or way.lineage)
            if run.agent is True and not (lead or assistants):
                run.notes.append("This workspace has no agent; plain retrieval was used.")
            run.agent = wanted and run.agent is not False
            step.set(decision="agent" if run.agent else "plain retrieval",
                     invoked=[a.name for a in way.invoked] if way else [], forced_off=run.agent is False and wanted,
                     kept_from_conversation=[a.name for a in kept])
        return lead, way

    def _agent(self, run: Run, collection, lead, way) -> list[dict]:
        from rag_core.agent.harness import run as run_agent
        if way.spec or way.lineage:
            run.notes.append("Specification writing and lineage tracing run in the Streamlit app for now.")
        with tracing.span("agent", "stage", lead=lead.name if lead else "", invoked=[a.name for a in way.invoked],
                          question=way.question):
            rows, steps = run_agent(way.question, lead, collection, way.invoked, way.ask_primary, run.limit)
        run.agent_steps = steps
        return rows

    def _checkpoint(self, run: Run) -> None:
        run.set_status("awaiting_approval")  # first: a client that acts on the checkpoint event can approve at once
        run.push({"event": "checkpoint", "name": "evidence", "mode": run.approve, "evidence": run.evidence})
        with tracing.span("checkpoint.approval", "check", mode=run.approve, offered=len(run.evidence)) as step:
            timed_out = False
            if run.approve == "auto":
                run.approved = [e["id"] for e in run.evidence]
            else:
                timed_out = not run._wait_for_decision(APPROVAL_TIMEOUT)
            step.set(approved=len(run.approved or []), timed_out=timed_out)
        if not run.approved:
            run.notes.append("Nobody approved the evidence in time: the run was cancelled." if timed_out else
                             "No evidence approved: the run was cancelled before any answer was generated.")
            run.set_status("cancelled")

    def _generate(self, run: Run) -> None:
        from rag_core.evidence import ungrounded
        run.set_status("generating")
        keep = set(run.approved or [])
        rows = [r for r, c in zip(run._rows, run.evidence) if c["id"] in keep]
        with tracing.span("wait.model", "check") as wait:
            self._take_model_lock(wait)
        try:
            result = run._collection.answer(run.query, rows, include_images=False)
        finally:
            MODEL_LOCK.release()
        run.answer = str(result.get("answer") or "")
        run.answer_status = str(result.get("status") or "")
        run.citations = list(dict.fromkeys(CITATION.findall(run.answer)))
        with tracing.span("check.ungrounded", "check") as step:
            run.flags = ungrounded(run.answer, rows, run.query)
            step.set(flagged=run.flags, skipped=not run.flags)
        # The warning travels with the answer whatever the model wrote: a model may drop it, this code will not.
        if any(SYNTHETIC.search(str(r.get("text", ""))) for r in rows):
            run.notes.append(SYNTHETIC_NOTE)
        run.push({"event": "result", "answer": run.answer, "citations": run.citations, "flags": run.flags,
                  "status": run.answer_status})
        if run.judge:
            self._judge(run, rows)

    def _judge(self, run: Run, rows: list[dict]) -> None:
        """On demand only: score the answer against the approved evidence (accuracy, grounding, citations)."""
        from rag_core.evidence import judge_applicable
        from rag_core.judging.llm_as_judge import LLMAsJudge
        run.set_status("judging")
        with tracing.span("judge", "model", model=run.judge) as step:
            if not judge_applicable("document", run.query, run.answer_status or "generated"):
                step.set(skipped=True, reason="Only generated answers are judged.")
                run.notes.append("The judge was skipped: only generated answers are judged.")
            else:
                with tracing.span("wait.model", "check") as wait:
                    self._take_model_lock(wait)
                score = context = None
                try:
                    judge = LLMAsJudge(run.judge)
                    with tracing.span("judge.answer", "model") as part:
                        try:
                            score = judge.evaluate(run.query, run.answer, rows)
                            part.set(overall=score.get("overall"))
                        except Exception as exc:
                            part.set(error=f"{type(exc).__name__}: {exc}"[:300])
                    with tracing.span("judge.context", "model", passages=len(rows)) as part:
                        try:
                            context = judge.rate_context(run.query, rows)
                            part.set(precision=context["precision"], sufficient=context["sufficient"])
                        except Exception as exc:
                            part.set(error=f"{type(exc).__name__}: {exc}"[:300])
                except Exception as exc:  # a failed judge never fails the answer
                    step.set(error=f"{type(exc).__name__}: {exc}"[:300])
                finally:
                    MODEL_LOCK.release()
                if score or context:
                    run.judgment = {**(score or {}), "context": context}
                    step.set(overall=(score or {}).get("overall"), correctness=(score or {}).get("correctness"),
                             groundedness=(score or {}).get("groundedness"),
                             citation_support=(score or {}).get("citation_support"),
                             context_precision=(context or {}).get("precision"))
                if not score:
                    run.notes.append("Judge unavailable for the answer; it is kept without a score.")
        run.push({"event": "judge", "model": run.judge, "judgment": run.judgment})


# ---- saved runs ---------------------------------------------------------------------------------------------
SUMMARY_KEYS = ("id", "scope", "question", "model", "status", "created", "agent", "retrieval", "totals", "conversation")


def saved_runs(limit: int = 100) -> list[dict]:
    folder = runs_dir()
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("*.json"), reverse=True)[:limit]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            out.append({k: data.get(k) for k in SUMMARY_KEYS})
        except (OSError, ValueError, AttributeError):
            continue
    return out


def load_run(run_id: str) -> dict | None:
    if not RUN_ID.fullmatch(run_id or ""):
        return None
    path = runs_dir() / f"{run_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def replay(data: dict) -> list[dict]:
    """The event stream of a saved run, rebuilt from its spans, in the shapes a live run emits.

    Spans are walked as a tree (start, children by start time, end), so starts and ends always nest. Then come
    the result (or error), the final status and `done` (marked `replay: true`)."""
    spans = [s for s in data.get("spans") or [] if isinstance(s, dict) and s.get("id")]
    ids = {s["id"] for s in spans}
    children, roots = defaultdict(list), []
    for s in sorted(spans, key=lambda s: s.get("start") or 0):
        (children[s["parent"]] if s.get("parent") in ids and s.get("parent") != s["id"] else roots).append(s)
    events: list[dict] = []
    seen: set[str] = set()

    def walk(s: dict) -> None:
        if s["id"] in seen:
            return
        seen.add(s["id"])
        if s.get("name") == "checkpoint.approval" and data.get("evidence"):
            events.append({"event": "checkpoint", "name": "evidence", "mode": data.get("approve", "manual"),
                           "evidence": data["evidence"]})
        events.append({"event": "span.start", "span": {**s, "end": None, "ms": None, "status": "running",
                                                         "error": ""}})
        for child in children[s["id"]]:
            walk(child)
        events.append({"event": "span.end", "span": s})

    for root in roots:
        walk(root)
    if data.get("evidence") and not any(e["event"] == "checkpoint" for e in events):
        events.append({"event": "checkpoint", "name": "evidence", "mode": data.get("approve", "manual"),
                       "evidence": data["evidence"]})
    if data.get("answer"):
        events.append({"event": "result", "answer": data["answer"], "citations": data.get("citations") or [],
                       "flags": data.get("flags") or [], "status": data.get("answer_status") or "generated"})
    if data.get("error"):
        events.append({"event": "error", "message": data["error"]})
    if data.get("status"):
        events.append({"event": "status", "status": data["status"]})
    events.append({"event": "done", "run": {k: data.get(k) for k in SUMMARY_KEYS}, "replay": True})
    return [{**e, "seq": i} for i, e in enumerate(events)]
