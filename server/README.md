# Knowledge Compass API (`server/`)

FastAPI backend for the React app (`web/`). It reuses `rag_core` unchanged; the Streamlit app keeps working
beside it. Design: [spec.md](../spec.md) section 7.

## Start

```bash
cd or/work
../../.venv-rag/bin/python -m server               # http://127.0.0.1:8010
../../.venv-rag/bin/python -m server --port 8765   # another port
../../.venv-rag/bin/python -m server --reload      # restart on code changes (development)
```

- Binds to `127.0.0.1` only: the API has no authentication and is meant for the local machine.
- Dependencies: `requirements/server.txt` (FastAPI; uvicorn and starlette come with chromadb).
- When `web/dist` exists (`npm run build` in `web/`), the same process serves the web app at `/`. In development
  run `npm run dev` in `web/`; Vite proxies `/api` to port 8010.
- Runs are saved in `<index dir>/runs/<id>.json` (`.rag/runs/` by default, `$RAG_INDEX_DIR/runs/` when set).
- Interactive docs: `http://127.0.0.1:8010/docs`.

## Endpoints

| Method and path | Request | Response |
| --- | --- | --- |
| `GET /api/health` | | `{ok, models_loaded: [slot], runs_in_memory}` |
| `GET /api/workspaces` | | `[{name, kind: "workspace"\|"dataset", datasets, ready, missing, sources?, agent, assistants}]` |
| `GET /api/models?scope=` | `scope` optional | `{default, models: [{key, name, ready, online}]}` |
| `GET /api/settings/retrieval` | | `{defaults: {dense, lexical, …}, decompose: [...], rewrite: [...], reranker}` |
| `POST /api/runs` | `{scope, question, model?, limit?, agent?, approve?, retrieval?}` | `{id}`; 422 on a bad body or bad retrieval settings |
| `GET /api/runs` | | Run summaries, newest first (live and saved) |
| `GET /api/runs/{id}` | | The whole run (live or saved); 404 if unknown |
| `GET /api/runs/{id}/events` | `?after=seq`, or header `Last-Event-ID` | Server-sent events (below); live or replayed |
| `POST /api/runs/{id}/approve` | `{evidence_ids: [...]}` (empty = cancel) | `{ok, approved, cancelled}`; 409 if not waiting; 422 for an id that was not offered |
| `GET /api/experiments` | | `[{name, dataset, preset, date, scored}]` from `docs/experiments/*.json` |
| `GET /api/experiments/{name}` | | One experiment report (JSON) |
| `GET /api/design` | | `[{name, title, path, group}]`: the documents the Design page may show |
| `GET /api/design/{name}` | | `{name, title, path, group, markdown}`; 404 for anything not on the list |

### Examples

Start a run:

```http
POST /api/runs
{"scope": "mas610", "question": "Who counts as a resident in B2_2_I?", "model": "disk:qwen3-8b",
 "limit": 6, "agent": false, "approve": "manual", "retrieval": {"lexical": 0, "decompose": "rules"}}

200 {"id": "20261225-101502-3fa9c1"}
```

Defaults: `model` = the catalog's default answer model, `limit` = 6 (2–12), `agent` = false, `approve` = `manual`,
`retrieval` = `{}` (today's behaviour). `retrieval` accepts only the keys of `GET /api/settings/retrieval`
`defaults`, with the same types; `rerank` must be empty or the offered `reranker`.

Approve two evidence rows (ids come from the `checkpoint` event or `GET /api/runs/{id}` → `evidence[].id`):

```http
POST /api/runs/20261225-101502-3fa9c1/approve
{"evidence_ids": ["E2", "E4"]}

200 {"ok": true, "approved": 2, "cancelled": false}
```

A run (`GET /api/runs/{id}`):

```json
{"id": "20261225-101502-3fa9c1", "scope": "mas610", "question": "…", "model": "disk:qwen3-8b",
 "status": "done", "created": 1798193702.1, "finished": 1798193731.4, "agent": false,
 "retrieval": "lexical=0 · decompose=rules", "retrieval_settings": {"lexical": 0, "decompose": "rules"},
 "limit": 6, "approve": "manual",
 "evidence": [{"id": "E2", "location": "guide.md::line=3", "source": "guide.md", "page": null, "kind": "passage",
               "text": "…", "score": 0.81, "semantic": 0.7, "lexical": 0.2, "acronym": null, "rerank": null,
               "matched_query": "", "sql": "", "chunking": "fixed"}],
 "approved": ["E2", "E4"], "answer": "… [guide.md::line=3]", "answer_status": "generated",
 "citations": ["guide.md::line=3"], "flags": [], "agent_steps": [], "error": "", "notes": [],
 "totals": {"tokens_in": 1830, "tokens_out": 212, "cost_usd": 0, "model_ms": 21450.2, "steps": 14},
 "spans": [{"id": "s1", "name": "question", "kind": "run", "parent": null, "…": "…"}]}
```

## Event stream

`GET /api/runs/{id}/events` is `text/event-stream`. Each message has an `id:` line (the event's `seq`) and one
`data:` line holding JSON; there is no `event:` line, so `EventSource.onmessage` receives everything and the type
is the `event` field. Every event has `seq` (0, 1, 2, … in order).

```text
id: 3
data: {"event": "span.end", "span": {"id": "s3", "name": "open.collection", "kind": "store", "parent": "s1", "start": 1798193702.2, "end": 1798193703.0, "ms": 812.4, "status": "ok", "attrs": {"scope": "mas610", "sources": 12}, "error": ""}, "seq": 3}
```

| `event` | Fields | When |
| --- | --- | --- |
| `span.start` | `span` (`end`, `ms` null, `status: "running"`) | A step begins |
| `span.end` | `span` (`id, name, kind, parent, start, end, ms, status, attrs, error`) | A step ends: `status` is `ok`, `error` or `skipped` |
| `status` | `status` | The run changes state |
| `checkpoint` | `name: "evidence"`, `mode: "manual"\|"auto"`, `evidence: [card]` | Evidence is ready for approval (right after status `awaiting_approval`) |
| `result` | `answer, citations, flags, status` | The answer is generated and checked |
| `error` | `message` | The run failed (the failing span has `status: "error"`) |
| `done` | `run` (summary), `replay: true` when replayed | Always last; the run is saved before it is sent |

Span `kind` is `run` (the root, named `question`), `stage`, `model`, `tool`, `check` or `store`. Typical order of
a manual run:

```text
span.start question → status retrieving → span wait.model → span open.collection → span retrieve.documents …
→ status awaiting_approval → checkpoint → span.start checkpoint.approval … (a person approves) …
span.end checkpoint.approval → status generating → span wait.model → span generate → span check.ungrounded
→ result → span.end question → status done → done
```

- **Reconnecting**: pass `?after=<last seq seen>`; an `EventSource` that reconnects sends `Last-Event-ID` and
  gets only newer events. A comment line `: keep-alive` is sent every ~15 s while nothing happens.
- **Saved runs** (finished and no longer in memory, e.g. after a restart) are **replayed** from their saved spans:
  `checkpoint` (if evidence was found), `span.start` / `span.end` nested as a tree, then `result` or `error`,
  the final `status` and `done` with `replay: true`. The web app can draw a saved run with the same code as a
  live one. Replayed `span.start` events carry the span's final `attrs`.

## Run states

```text
queued → retrieving → awaiting_approval → generating → done
              │               │
              └──► error      ├──► cancelled   (empty approval, or nobody approved within 30 minutes)
                              └──► error       (generation failed)
```

- `approve: "auto"` passes the checkpoint at once with every evidence row approved (tests and quick checks); such
  a run refuses `POST /approve` with 409.
- Only the approved rows reach the answer model.
- A run can be approved once; a second approval, a late one, or one for a finished run gets 409.
- No evidence found is an `error` run ("No evidence found …").
- The 50 most recent finished runs stay in memory; older ones are read from disk.

## The model lock

Local models share memory and the GGUF engine is not re-entrant, so model work is serialized by one process-wide
lock (`server.runs.MODEL_LOCK`):

- A run holds it while it opens the collection and retrieves (retrieval may embed the query, rerank, or rewrite
  the question with the model), and again while it generates the answer.
- It is **not** held while a run waits at the approval checkpoint, so one run waiting for a person never blocks
  another.
- Each acquisition is a `wait.model` span: `skipped` with `queued: false` when the lock was free; otherwise
  `queued: true` and `waited_ms`, so the browser can show that a run is queued behind another.
- One collection is open at a time (`server.app.open_collection` caches the last scope and model).
