"""The API: projects (scan, build, delete), questions (runs with live events), settings and the documents.

    python -m backend            # http://127.0.0.1:8010, also serves web/dist when it is built

Every error is JSON: {"detail": "..."}. Endpoints are listed in docs/ARCHITECTURE.md.
"""

from dataclasses import asdict, fields
import json
from pathlib import Path
import re
import threading
import time

from flask import Flask, Response, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from rag import config, datasets, ingest
from rag.chunking import STRATEGIES
from rag.config import ROOT, authorize, load_env
from rag.retrieval import DECOMPOSE, RERANKER, REWRITE, Settings, for_scope, profile

from .runs import Engine, Run, load_run, replay, saved_runs

load_env()
WEB = ROOT / "web" / "dist"
DATA = ROOT / "data"
app = Flask(__name__, static_folder=None)
app.json.sort_keys = False


# ---- requests and errors ------------------------------------------------------------------------------------------
@app.before_request
def only_this_machine():
    """The API can read folders, so a web page that resolves its own name to 127.0.0.1 must not reach it."""
    if request.host.rsplit(":", 1)[0] not in {"127.0.0.1", "localhost"}:
        abort(403, "Open the app at http://127.0.0.1.")


@app.errorhandler(HTTPException)
def http_error(error):
    return jsonify(detail=error.description), error.code


@app.errorhandler(ValueError)
def bad_value(error):
    """The engine raises ValueError with a message written for the person using it."""
    return jsonify(detail=str(error)), 422


def body() -> dict:
    data = request.get_json()
    if not isinstance(data, dict):
        raise ValueError("Send a JSON object.")
    return data


def value(data: dict, key: str, kind, default=None, *, low=None, high=None):
    """One checked field. `low` and `high` bound a number, or the length of a text or list."""
    if key not in data and default is not None:
        return default
    found = data.get(key)
    if not isinstance(found, kind) or (kind is int and isinstance(found, bool)):
        raise ValueError(f"{key} is missing or has the wrong type.")
    size = found if kind is int else len(found)
    if (low is not None and size < low) or (high is not None and size > high):
        raise ValueError(f"{key} must be between {low or 0} and {high}{'' if kind is int else ' long'}.")
    return found


# ---- projects -----------------------------------------------------------------------------------------------------
_open: dict = {}


def open_project(scope: str, model: str):
    """The engine opens a project through this while it holds the model lock. One stays open, to keep memory predictable."""
    if (scope, model) not in _open:
        project = datasets.open_project(scope, model)
        _open.clear()
        _open[scope, model] = project
    return _open[scope, model]


engine = Engine(lambda scope, model: open_project(scope, model))


class Build:
    """One build at a time, in the background. The Data page polls `state`."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"status": "idle"}

    def start(self, folder: str, name: str, choices: dict) -> None:
        if not self.lock.acquire(blocking=False):
            abort(409, "Another project is being built. Wait until it is ready.")
        self.state = {"status": "running", "name": name, "folder": folder, "message": "Starting", "fraction": 0.0,
                      "results": [], "error": "", "started": time.time()}
        threading.Thread(target=self._work, args=(folder, name, choices), daemon=True, name="build").start()

    def _work(self, folder, name, choices):
        def progress(message, fraction):
            self.state = {**self.state, "message": message, "fraction": round(fraction, 4)}
        try:
            results = ingest.build(folder, name, choices, progress)
            self.state = {**self.state, "status": "done", "results": [asdict(r) for r in results]}
        except Exception as exc:
            text = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"
            self.state = {**self.state, "status": "error", "error": text[:500]}
        finally:
            _open.clear()  # the next question opens the new indexes
            self.lock.release()


builder = Build()


@app.get("/api/health")
def health():
    return jsonify(ok=True, models_loaded=sorted(config.loaded), embedding_ready=config.ready(config.EMBEDDER))


@app.get("/api/projects")
def projects():
    saved = datasets.saved_datasets()
    out = []
    for name, parts in datasets.saved_workspaces().items():
        missing = [p for p in parts if p not in saved]
        out.append({"name": name, "kind": "workspace", "datasets": parts, "ready": datasets.find(name) is not None,
                    "issues": [f"{p}: not built" for p in missing]})
    for name, item in saved.items():
        issues = [f"{s['label']}: {s['issue']}" for s in item.sources() if s.get("issue")]
        out.append({"name": name, "kind": "dataset", "datasets": [name], "ready": not issues, "issues": issues,
                    "folder": item.location, "files": len({m["path"] for m in item.members})})
    return jsonify(out)


@app.delete("/api/projects/<name>")
def delete_project(name):
    if name in datasets.saved_workspaces():
        datasets.delete_workspace(name)
    elif name in datasets.saved_datasets():
        if builder.state.get("status") == "running" and builder.state["name"] == name:
            abort(409, "This project is being built.")
        datasets.delete_dataset(name)
    else:
        abort(404, "No such project.")
    _open.clear()
    return jsonify(ok=True)


@app.post("/api/workspaces")
def create_workspace():
    data = body()
    datasets.save_workspace(value(data, "name", str), value(data, "datasets", list, low=1, high=50))
    _open.clear()
    return jsonify(ok=True)


@app.get("/api/folders")
def folders():
    """Folders under data/ that can be built. Any other folder can be typed in."""
    built = {d.location: name for name, d in datasets.saved_datasets().items()}
    found = sorted(p for p in DATA.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name != "questions") \
        if DATA.is_dir() else []
    return jsonify(root=str(DATA), strategies=list(STRATEGIES),
                   folders=[{"name": p.name, "path": str(p), "project": built.get(str(p), "")} for p in found])


@app.post("/api/scan")
def scan():
    folder = value(body(), "folder", str, low=1, high=1000)
    files, notes = ingest.scan(folder)
    root = str(Path(folder).expanduser().resolve())
    saved = next((d for d in datasets.saved_datasets().values() if d.location == root), None)
    return jsonify(folder=root, name=saved.name if saved else Path(root).name, files=[asdict(f) for f in files], notes=notes)


@app.post("/api/build")
def build():
    data = body()
    folder = value(data, "folder", str, low=1, high=1000)
    name = datasets.check_name(value(data, "name", str))
    choices = value(data, "choices", dict, {})
    if not all(isinstance(c, dict) and all(isinstance(v, str) for v in c.values()) for c in choices.values()):
        raise ValueError("choices must map a file to its use and chunking.")
    ingest.choose(ingest.scan(folder)[0], choices)  # refuse a bad choice now, not after a minute
    builder.start(folder, name, choices)
    return jsonify(builder.state), 202


@app.get("/api/build")
def build_state():
    return jsonify(builder.state)


# ---- settings -----------------------------------------------------------------------------------------------------
@app.get("/api/models")
def models():
    scope = request.args.get("scope")

    def describe(role):
        return [{"key": k, "name": config.model_name(k), "ready": config.ready(k),
                 "online": k in config.ONLINE} for k in config.candidates(role, scope)]
    return jsonify(default=config.default_model("answer"), models=describe("answer"),
                   judge_default=config.default_model("judge"), judges=describe("judge"))


@app.get("/api/settings/retrieval")
def retrieval_settings():
    """What a question in this project starts from: the defaults, or its entry in rag/profiles.json."""
    scope = request.args.get("scope", "")
    return jsonify(defaults=for_scope(scope).as_dict(),
                   source="project profile" if profile(scope).get("settings") else "defaults",
                   decompose=list(DECOMPOSE), rewrite=list(REWRITE), reranker=RERANKER)


def check_retrieval(values: dict) -> dict:
    """Refuse unknown settings, wrong types and a reranker nobody offered."""
    defaults = Settings()
    if unknown := sorted(set(values) - {f.name for f in fields(Settings)}):
        raise ValueError(f"Unknown retrieval setting: {', '.join(unknown)}.")
    for name, given in values.items():
        default = getattr(defaults, name)
        kinds = (int, float) if isinstance(default, float) else type(default)
        if not isinstance(given, kinds) or isinstance(given, bool) != isinstance(default, bool):
            raise ValueError(f"{name} must be a {type(default).__name__}.")
    if values.get("rerank") and values["rerank"] not in {RERANKER, defaults.rerank}:
        raise ValueError("rerank must be empty or the reranker offered by GET /api/settings/retrieval.")
    Settings.from_dict(values)
    return values


# ---- questions ----------------------------------------------------------------------------------------------------
@app.post("/api/runs")
def create_run():
    data = body()
    question = value(data, "question", str, high=2000).strip()
    if len(question) < 2:
        raise ValueError("The question is empty.")
    judge = value(data, "judge", str, "", high=200)
    if judge:
        authorize(judge, "judge")
    approve = value(data, "approve", str, "manual")
    if approve not in ("manual", "auto"):
        raise ValueError("approve must be manual or auto.")
    history = value(data, "history", list, [], high=12)
    if not all(isinstance(t, dict) and isinstance(t.get("question"), str) and isinstance(t.get("answer", ""), str)
               for t in history):
        raise ValueError("history must be a list of earlier questions and answers.")
    run = engine.start(Run(
        scope=value(data, "scope", str, low=1, high=200), question=question,
        model=value(data, "model", str, "") or config.default_model(), limit=value(data, "limit", int, 6, low=2, high=12),
        approve=approve, retrieval=check_retrieval(value(data, "retrieval", dict, {})), judge=judge,
        conversation=value(data, "conversation", str, "", high=64),
        history=[{"question": t["question"][:2000], "answer": t.get("answer", "")[:8000]} for t in history]))
    return jsonify(id=run.id)


@app.get("/api/runs")
def list_runs():
    live = {r.id: r.summary() for r in engine.snapshot()}
    rows = [*live.values(), *(r for r in saved_runs() if r["id"] not in live)]
    return jsonify(sorted(rows, key=lambda r: r.get("created") or 0, reverse=True))


@app.get("/api/runs/<run_id>")
def get_run(run_id):
    run = engine.get(run_id)
    return jsonify(run.as_dict() if run else load_run(run_id) or abort(404, "No such run."))


@app.post("/api/runs/<run_id>/approve")
def approve_run(run_id):
    """Approve evidence ids; an empty list cancels the run. 409 when the run is not waiting for a person."""
    ids = value(body(), "evidence_ids", list)
    run = engine.get(run_id)
    if run is None:
        abort(*((409, "This run has finished.") if load_run(run_id) else (404, "No such run.")))
    try:
        run.decide(ids)
    except LookupError as exc:
        abort(422, str(exc))
    except ValueError as exc:
        abort(409, str(exc))
    return jsonify(ok=True, approved=len(ids), cancelled=not ids)


@app.get("/api/runs/<run_id>/events")
def events(run_id):
    """Server-sent events: each step's start and end, status changes, the checkpoint, the result, then `done`.

    A live run streams as it happens; a saved one is replayed in the same shapes. A reconnecting browser sends
    Last-Event-ID, and events it already has are skipped."""
    after = request.args.get("after", -1, int)
    seen = request.headers.get("Last-Event-ID", "")
    after = max(after, int(seen)) if re.fullmatch(r"\d{1,9}", seen) else after
    run = engine.get(run_id)
    saved = None if run else load_run(run_id) or abort(404, "No such run.")

    def line(event):
        return f"id: {event['seq']}\ndata: {json.dumps(event, default=str)}\n\n"

    def stream():
        if run is None:
            yield from (line(e) for e in replay(saved) if e["seq"] > after)
            return
        sent, idle = max(after + 1, 0), 0
        while True:
            batch = run.events[sent:]
            yield from map(line, batch)
            sent += len(batch)
            if any(e["event"] == "done" for e in batch) or (run._saved and sent >= len(run.events) and not batch):
                return
            idle = 0 if batch else idle + 1
            if idle and idle % 150 == 0:  # about every 15 s, so the connection stays open
                yield ": keep-alive\n\n"
            time.sleep(0.1)

    return Response(stream(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache"})


# ---- documents ----------------------------------------------------------------------------------------------------
def documents() -> dict[str, Path]:
    """The Markdown files the Guide page shows. A name maps to one of these paths, never to a path from the browser."""
    found = {"README": ROOT / "README.md", **{p.stem: p for p in sorted((ROOT / "docs").glob("*.md"))},
             "FINE_TUNING": ROOT / "fine_tuning" / "README.md"}
    order = ["LAB", "README"]  # the lab first: it is where a new person starts
    return {n: found[n] for n in sorted(found, key=lambda n: (order.index(n) if n in order else 9, n)) if found[n].is_file()}


def _document(name: str, path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), name)
    return {"name": name, "title": title, "path": path.relative_to(ROOT).as_posix(), "markdown": text}


@app.get("/api/docs")
def docs():
    return jsonify([{k: v for k, v in _document(n, p).items() if k != "markdown"} for n, p in documents().items()])


@app.get("/api/docs/<name>")
def doc(name):
    path = documents().get(name) or abort(404, "No such document.")
    return jsonify(_document(name, path))


# ---- the built web app --------------------------------------------------------------------------------------------
@app.get("/", defaults={"path": ""})
@app.get("/<path:path>")
def web(path):
    if path == "api" or path.startswith("api/"):
        abort(404, "No such endpoint.")
    if not (WEB / "index.html").is_file():
        return "The web app is not built yet. Run: cd web && npm install && npm run build", 503
    return send_from_directory(WEB, path if path and (WEB / path).is_file() else "index.html")
