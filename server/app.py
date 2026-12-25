"""FastAPI backend for the React app. It reuses rag_core as is; the Streamlit app keeps working beside it.

    ../../.venv-rag/bin/python -m server            # http://127.0.0.1:8010, serves web/dist when built

Endpoints, event stream and run states: server/README.md.
"""

from __future__ import annotations

import asyncio
from dataclasses import fields
import json
from pathlib import Path
import re

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from rag_core.retrieval.settings import DECOMPOSE, REWRITE, Settings
from .runs import Engine, Run, load_run, replay, saved_runs

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web" / "dist"
DOCS = ROOT / "docs"
EXPERIMENTS = DOCS / "experiments"
NAME = re.compile(r"[\w.-]{1,120}")

# Markdown documents the web app's Design page may show. Only these are ever read: names map to fixed paths.
# Files that do not exist yet (written by other work streams) are simply not listed until they appear.
DESIGN_DOCS = ("docs/GETTING_STARTED.md", "docs/FAQ.md", "docs/MAS610_README.md", "docs/MAS610_LEARNING_GUIDE.md", "docs/MAS610_WORK_LOG.md",
               "docs/MAS610_FINETUNE_GUIDE.md",
               "docs/MAS610_CELL_AGENT.md", "docs/MAS610_SEMANTIC_CONTEXT.md", "plan.md", "spec.md",
               "docs/MAS610_KNOWLEDGE_LAYER.md", "docs/MAS610_LINEAGE_SAMPLES.md", "docs/RARITY_WEIGHTING.md", "docs/MAS610_FINETUNE_RUN3.md",
               "docs/MODULARITY_REVIEW.md",
               "docs/MAS610_RELIABILITY_GUIDE.md", "docs/RAG_LEARNING_LOG.md")


def open_collection(scope: str, model: str):
    """A workspace or a dataset, opened like the Ask page does. Cached per scope and model.

    Called by the engine while it holds the model lock, so two runs never open collections at once."""
    from rag_core.collection import RAGCollection
    from rag_core.datasets import index_dir, resolve_sources, saved_datasets
    from rag_core.workspaces import open_workspaces
    key = (scope, model)
    if key in _collections:
        return _collections[key]
    found = open_workspaces().get(scope) or saved_datasets().get(scope)
    if found is None:
        raise ValueError(f"No workspace or dataset named {scope!r}.")
    members = [m for m in resolve_sources(found) if not m.get("issue")]
    collection = RAGCollection(members, found.methods[0], found.model, model, cache_dir=index_dir(),
                               vector_backend=found.backend, scope=scope)
    _collections.clear()  # one open collection at a time keeps memory predictable
    _collections[key] = collection
    return collection


_collections: dict = {}
engine = Engine(open_collection)
app = FastAPI(title="Knowledge Compass API", version="0.1")


class Turn(BaseModel):
    question: str = Field(max_length=2000)
    answer: str = Field("", max_length=8000)


class Ask(BaseModel):
    scope: str = Field(min_length=1, max_length=200)
    question: str = Field(min_length=2, max_length=2000)
    model: str = ""
    limit: int = Field(6, ge=2, le=12)
    agent: bool | None = None  # None: the question decides (routing); False forces plain retrieval
    judge: str = Field("", max_length=200)  # a judge model key; empty means no judge
    approve: str = Field("manual", pattern="^(manual|auto)$")
    retrieval: dict = Field(default_factory=dict)
    conversation: str = Field("", max_length=64)
    history: list[Turn] = Field(default_factory=list, max_length=12)  # earlier turns of the chat, oldest first


class Approval(BaseModel):
    evidence_ids: list[str] = Field(default_factory=list)


def check_retrieval(values: dict) -> Settings:
    """Settings from the request, refusing unknown keys, wrong types and reranker paths nobody offered."""
    known = {f.name: f for f in fields(Settings)}
    defaults = Settings()
    unknown = sorted(set(values) - set(known))
    if unknown:
        raise ValueError(f"Unknown retrieval setting: {', '.join(unknown)}.")
    for name, value in values.items():
        default = getattr(defaults, name)
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, float):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        else:
            ok = isinstance(value, str)
        if not ok:
            raise ValueError(f"{name} must be a {type(default).__name__}.")
    if values.get("rerank"):
        from rag_core.experiments import RERANKER
        if values["rerank"] not in {RERANKER, defaults.rerank}:
            raise ValueError("rerank must be empty or the reranker offered by GET /api/settings/retrieval.")
    return Settings.from_dict(values)


@app.get("/api/health")
def health():
    from rag_core.local_models import _loaded
    return {"ok": True, "models_loaded": sorted(list(_loaded)), "runs_in_memory": len(engine.runs)}


@app.get("/api/workspaces")
def workspaces():
    from rag_core.datasets import saved_datasets
    from rag_core.workspaces import open_workspaces, saved_workspaces
    from rag_core.agent.harness import team
    datasets = saved_datasets()
    usable = open_workspaces()
    out = []
    for name, parts in saved_workspaces().items():
        lead, helpers = team(name)
        out.append({"name": name, "kind": "workspace", "datasets": parts, "ready": name in usable,
                    "missing": [p for p in parts if p not in datasets],
                    "agent": lead.name if lead else "", "assistants": [a.name for a in helpers]})
    for name, ds in datasets.items():
        out.append({"name": name, "kind": "dataset", "datasets": [name], "ready": True, "missing": [],
                    "sources": len(ds.members), "agent": "", "assistants": []})
    return out


@app.get("/api/models")
def models(scope: str | None = None):
    from rag_core.catalog import DEFAULTS, candidates
    from rag_core.local_models import model_name, ready
    from rag_core.catalog import selected_judge

    def describe(keys):
        return [{"key": k, "name": model_name(k), "ready": ready(k) if k.startswith("disk:") else True,
                 "online": not k.startswith("disk:")} for k in keys]
    keys, judges = candidates("answer", scope), candidates("judge", scope)
    judge = selected_judge()
    return {"default": DEFAULTS["answer"] if DEFAULTS["answer"] in keys else (keys[0] if keys else ""),
            "models": describe(keys),
            "judge_default": judge if judge in judges else (judges[0] if judges else ""), "judges": describe(judges)}


@app.get("/api/settings/retrieval")
def retrieval_settings(scope: str = ""):
    """The settings a run in this workspace starts from: the defaults, or its profile in retrieval_profiles.json."""
    from rag_core.experiments import RERANKER
    from rag_core.retrieval.corpus import profile
    from rag_core.retrieval.settings import for_scope
    has_profile = bool(scope and profile(scope).get("settings"))
    return {"defaults": (for_scope(scope) if scope else Settings()).as_dict(),
            "source": "dataset profile" if has_profile else "defaults",
            "decompose": list(DECOMPOSE), "rewrite": list(REWRITE), "reranker": RERANKER}


@app.post("/api/runs")
def create_run(body: Ask):
    from rag_core.catalog import DEFAULTS
    try:
        check_retrieval(body.retrieval)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if body.judge:
        from rag_core.catalog import authorize
        try:
            authorize(body.judge, "judge")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    question = body.question.strip()
    if len(question) < 2:
        raise HTTPException(422, "The question is empty.")
    run = engine.start(Run(scope=body.scope, question=question, model=body.model or DEFAULTS["answer"],
                           limit=body.limit, agent=body.agent, approve=body.approve, retrieval=body.retrieval,
                           judge=body.judge, conversation=body.conversation,
                           history=[t.model_dump() for t in body.history]))
    return {"id": run.id}


@app.get("/api/runs")
def list_runs():
    live = {r.id: r.summary() for r in engine.snapshot()}
    rows = list(live.values()) + [r for r in saved_runs() if r["id"] not in live]
    return sorted(rows, key=lambda r: r.get("created") or 0, reverse=True)


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    if run := engine.get(run_id):
        return run.as_dict()
    if data := load_run(run_id):
        return data
    raise HTTPException(404, "No such run.")


@app.post("/api/runs/{run_id}/approve")
def approve(run_id: str, body: Approval):
    """Approve evidence ids; an empty list cancels the run. 409 when the run is not waiting for a person."""
    run = engine.get(run_id)
    if run is None:
        if load_run(run_id):
            raise HTTPException(409, "This run has finished.")
        raise HTTPException(404, "No such run.")
    try:
        run.decide(body.evidence_ids)
    except LookupError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True, "approved": len(body.evidence_ids), "cancelled": not body.evidence_ids}


def _sse(event: dict) -> str:
    return f"id: {event['seq']}\ndata: {json.dumps(event, default=str)}\n\n"


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str, after: int = -1, last_event_id: str | None = Header(None)):
    """Server-sent events: every span start and end, status changes, the checkpoint, the result, then `done`.

    A live run streams as it happens; a saved run is replayed from its spans in the same shapes. Events with
    seq <= `after` (or the Last-Event-ID header an EventSource sends when it reconnects) are skipped."""
    if last_event_id and last_event_id.strip().lstrip("-").isdigit():
        after = max(after, int(last_event_id))
    run = engine.get(run_id)
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    if run is None:
        data = load_run(run_id)
        if data is None:
            raise HTTPException(404, "No such run.")
        saved = [e for e in replay(data) if e["seq"] > after]

        async def from_disk():
            for event in saved:
                yield _sse(event)

        return StreamingResponse(from_disk(), media_type="text/event-stream", headers=headers)

    async def live():
        sent = max(after + 1, 0)
        idle = 0
        while True:
            batch = run.events[sent:]
            for event in batch:
                yield _sse(event)
            sent += len(batch)
            if any(e.get("event") == "done" for e in batch):
                return
            idle = 0 if batch else idle + 1
            if idle and idle % 150 == 0:  # about every 15 s, so proxies keep the connection open
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.1)

    return StreamingResponse(live(), media_type="text/event-stream", headers=headers)


@app.get("/api/experiments")
def experiments():
    if not EXPERIMENTS.is_dir():
        return []
    out = []
    for path in sorted(EXPERIMENTS.glob("*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"name": path.stem, "dataset": data.get("dataset"), "preset": data.get("preset"),
                    "date": data.get("date"), "scored": data.get("scored")})
    return out


@app.get("/api/experiments/{name}")
def experiment(name: str):
    path = EXPERIMENTS / f"{name}.json"
    if not NAME.fullmatch(name) or ".." in name or not path.is_file():
        raise HTTPException(404, "No such experiment.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(500, f"The experiment file could not be read: {exc}") from exc


# ---- design documents ---------------------------------------------------------------------------------------
def design_docs() -> dict[str, dict]:
    """Whitelisted Markdown files by name (the file stem): fixed paths, plus every docs/experiments/*.md."""
    paths = [ROOT / p for p in DESIGN_DOCS]
    if EXPERIMENTS.is_dir():
        paths += sorted(EXPERIMENTS.glob("*.md"), reverse=True)
    out = {}
    for path in paths:
        if path.is_file() and path.stem not in out:
            group = "experiments" if path.parent == EXPERIMENTS else ("project" if path.parent == ROOT else "design")
            out[path.stem] = {"name": path.stem, "path": path.relative_to(ROOT).as_posix(), "group": group,
                              "file": path}
    return out


def _title(markdown: str, fallback: str) -> str:
    for line in markdown.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


@app.get("/api/design")
def design():
    out = []
    for doc in design_docs().values():
        try:
            text = doc["file"].read_text(encoding="utf-8")
        except OSError:
            continue
        out.append({"name": doc["name"], "title": _title(text, doc["name"]), "path": doc["path"],
                    "group": doc["group"]})
    return out


@app.get("/api/design/{name}")
def design_doc(name: str):
    doc = design_docs().get(name)
    if doc is None:
        raise HTTPException(404, "No such design document.")
    try:
        text = doc["file"].read_text(encoding="utf-8")
    except OSError as exc:
        raise HTTPException(404, "No such design document.") from exc
    return {"name": doc["name"], "title": _title(text, doc["name"]), "path": doc["path"], "group": doc["group"],
            "markdown": text}


# ---- built web app ------------------------------------------------------------------------------------------
if WEB.is_dir():
    if (WEB / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "No such endpoint.")
        file = (WEB / path).resolve()
        if path and file.is_file() and file.is_relative_to(WEB.resolve()):
            return FileResponse(file)  # favicon, robots.txt and other files at the top of dist/
        return FileResponse(WEB / "index.html")
