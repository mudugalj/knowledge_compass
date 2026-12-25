# Knowledge Compass: phase 1 specification

Written for: engineers building phase 1 of [plan.md](plan.md), and the project owner reviewing it.

## 1. Goal

See every step of a question live, measure every retrieval technique with recall@k, and do it from a React app
backed by FastAPI, while the Streamlit app keeps working on the same `rag_core`.

## 2. Architecture

```
web/ (React + Vite + TypeScript)          server/ (FastAPI)                  rag_core/ (unchanged API)
  Ask: question, live DAG, timeline  ──►   POST /api/runs  ─────────────►    RAGCollection.retrieve / answer
       evidence approval, answer     ◄──   GET  /api/runs/{id}/events (SSE)   agent.harness.run
  Runs: saved runs                         POST /api/runs/{id}/approve        tracing (spans)
  Experiments: recall@k tables             GET  /api/experiments              experiments (ablation)
```

- One Python process serves the API and, in production mode, the built web files.
- Models stay loaded between questions (the existing `runtime` slots).
- Runs are saved as JSON in `.rag/runs/` (one file per run): the checkpoint for review and replay.

## 3. Tracing (`rag_core/tracing.py`)

A **span** is one step:

| Field | Meaning |
| --- | --- |
| `id`, `parent` | Tree structure; the run is the root |
| `name` | Stable step name, e.g. `retrieve.dense`, `sql.write`, `generate` |
| `kind` | `stage`, `model`, `tool`, `check`, `store` (for colouring and the dependency view) |
| `start`, `end`, `ms` | Wall-clock times |
| `status` | `running`, `ok`, `error`, `skipped` |
| `attrs` | Small, readable facts: counts, top sources, SQL text, model name, tokens in/out, cost |
| `error` | Exception type and first line |

API:

```python
with tracing.run("ask", question=q) as trace:           # root; trace.spans is the list
    with tracing.span("retrieve", kind="stage") as s:
        s.set(passages=8)
tracing.subscribe(callback)                               # each start/end event goes to the callback
```

- Spans use a `contextvars` stack, so nested functions need no extra arguments; work in other threads is
  attached through `tracing.bind()`.
- With no active run, `span()` is a cheap no-op: tests and the Streamlit app are unaffected.
- Attribute values are truncated (strings to 2,000 characters, lists to 20 items).

Instrumented steps: `filters`, `embed.query`, `retrieve.documents` (with `dense`, `bm25`, `fuse`, `rerank`,
`diversify` inside each source search), `query.rewrite`, `query.decompose`, `cells.lookup`, `sql.route`,
`sql.write`, `sql.run`, `supersede`, `budget`, `prompt.build`, `generate`, `citations.map`, `check.ungrounded`,
`agent.plan`, `agent.tool.<name>`.

## 4. Retrieval settings (`rag_core/retrieval/settings.py`)

One frozen dataclass, read through a context variable so a run or an experiment can change it without touching
callers:

| Setting | Default | Effect |
| --- | --- | --- |
| `dense` | `True` | Use cosine similarity (weight 1) |
| `lexical` | `0.35` | BM25 weight (0 = off) |
| `acronym` | `0.75` | Acronym weight |
| `metadata` | `0.8` | Metadata-match weight |
| `rerank` | `""` | Cross-encoder model id or folder; empty = off (env `RAG_RERANKER` still honoured) |
| `diversify` | `True` | Per-file and table-row caps |
| `supersede` | `True` | Drop narrated twins of a complete SQL result |
| `decompose` | `"off"` | `off`, `rules`, `llm` |
| `rewrite` | `"off"` | `off`, `llm` (keyword expansion), `hyde` (hypothetical passage) |

Defaults reproduce today's behaviour exactly.

Multi-query: when `decompose` or `rewrite` yields several queries, each is retrieved, the results are merged by
`chunk_id` keeping the best score, then diversified once. The original question is always one of the queries.

## 5. Experiment harness (`rag_core/experiments.py`)

```
python -m rag_core.experiments mas610 data/questions/mas610.json --preset ablation --k 1,3,5,8
```

- Opens a saved dataset; retrieval only (`documents()` plus the no-model cell lookup); no answer model unless a
  combination uses LLM rewrite or decomposition.
- A question is **scorable** when every expected source is a chunked document of the dataset; others are listed as
  "SQL-only".
- Per combination: recall@1/3/5/8, MRR, mean latency, misses. Output `docs/experiments/<date>-<preset>.md` and
  `.json`.
- Presets: `ablation` (baseline, then one technique removed or added at a time), `full` (all combinations of the
  rule-based switches), `llm` (adds rewrite and decomposition with the 8B model).

## 6. Token accounting

`rag_core/tokens.py`: `count(model_key, text)` with the model's own tokenizer (llama.cpp `tokenize`, MLX and
Hugging Face tokenizers), falling back to characters ÷ 4. Generation spans record `tokens_in`, `tokens_out`,
`context_window`, `ms`, and for Claude `cost_usd` from `usage` and a price table in `models.json`.

## 7. API (`server/`)

| Method and path | Body / result |
| --- | --- |
| `GET /api/health` | `{ok, models_loaded}` |
| `GET /api/workspaces` | Workspaces and datasets with readiness |
| `GET /api/models?scope=` | Answer models allowed in the scope, with availability |
| `GET /api/settings/retrieval` | Defaults and allowed values (section 4) |
| `POST /api/runs` | `{scope, question, model, limit, agent: bool, approve: "manual"\|"auto", retrieval: {...}}` → `{id}`. Starts retrieval in a worker thread. |
| `GET /api/runs/{id}/events` | Server-sent events: `span.start`, `span.end`, `checkpoint`, `result`, `error`, `done` |
| `POST /api/runs/{id}/approve` | `{evidence_ids: [...]}` → generation continues |
| `GET /api/runs`, `GET /api/runs/{id}` | Saved runs (question, spans, evidence, answer, status) |
| `GET /api/experiments`, `GET /api/experiments/{name}` | Saved experiment reports |

Run states: `retrieving → awaiting_approval → generating → done | error`. With `approve: "auto"` the approval
checkpoint is passed at once (used by tests and quick checks).

One generation at a time: local models share memory, so runs queue behind a lock; the queue position is an event.

## 8. Web app (`web/`)

- **Ask**: workspace and model pickers, retrieval switches (collapsed), question box. Below it, three panes:
  1. **Flow**: a DAG of the run's steps (React Flow, laid out top to bottom). Node colour = kind; border =
     status; label = name and milliseconds; tokens on model nodes. Nodes appear as their spans start.
  2. **Timeline**: a waterfall of spans by start time and duration, like a distributed trace.
  3. **Details**: the selected node's attributes (SQL text, sources, tokens, error).
  Then the **evidence approval** cards (tick, then *Generate*), then the **answer** with citations linked to
  evidence and the ungrounded-value warning.
- **Runs**: list of saved runs; opening one shows the same three panes read-only.
- **Experiments**: one table per report, best value per column highlighted; misses per combination.

Dev: `npm run dev` (Vite proxy to `:8010`). Production: `npm run build` → `server` serves `web/dist`.

## 9. Not in phase 1

Chat memory, answer envelope, injection detector, breakers, MCP, ReAct, model routing, caches (plan.md phases 2–3).
The API leaves room: `retrieval` settings, the span `kind` field for dependencies, and saved runs for caching and
replay.

## 10. Tests

- Tracing: nesting, threads, errors, no-op without a run.
- Settings: defaults equal today's scores; each switch changes the score formula as stated.
- Experiments: scoring on fixed rows; scorable versus SQL-only split.
- API: FastAPI `TestClient` with a fake collection; event order; approval checkpoint; saved run.
