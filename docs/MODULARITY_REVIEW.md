# Modularity review

Written for: engineers who will change or extend Knowledge Compass. Read this before you move code between packages.

Date: 2026-12-25. Every figure below was computed from the code on that date: an AST pass over each `.py` file collects its `import` and `from … import` statements and any `importlib.import_module("…")` call with a literal name. Tests and `docs/` were left out of the graphs. The scripts are short and can be re-run; see "How to reproduce" at the end. `rag_core/knowledge/`, `server/` and `web/` were being written while this review ran, so their figures may already be out of date.

This document has four separate parts:

- [(a) What was removed](#a-what-was-removed)
- [(b) Current structure](#b-current-structure)
- [(c) Findings](#c-findings)
- [(d) Recommendations](#d-recommendations)

---

## (a) What was removed

The full list, with the reason for each item, the check that proved it unused and the restore command, is in
[`/Users/jayaprakash/Documents/Codex/2026-12-21/or/_removed_2026-12-25/README.md`](../../_removed_2026-12-25/README.md).

In short, the project was already tidy:

- **Two unused modules were moved out:** `rag_core/connectors/csv_small.py` and `rag_core/connectors/xml_document.py`. The connector registry sends `csv_small` to `csv_large.py` and `xml` to `sql_table.py`, so neither file was ever loaded.
- **One dead function was removed:** `connector_labels()` in `rag_core/pipeline.py`.
- **Three unused imports were removed:** `is_table` in `rag_evidence_app/app.py`, `Path` in `tests/test_spec.py` and `SimpleNamespace` in `tests/test_answer_reliability.py`.
- **Generated files were deleted:** `.DS_Store` and `__pycache__`. Both are recreated automatically.
- **Nothing was found to remove** in the archive, backup, duplicate, unused script or stale document categories.

After the change, all tests passed (281 then, 313 at the final check), and the Ask app and all six Streamlit pages ran without an exception in Streamlit's `AppTest`.

---

## (b) Current structure

### Package map

| Layer | Modules | Lines | What it owns |
|---|---|---:|---|
| Connectors | `rag_core/connectors/*` | ~950 | Read one kind of source into page or row records. Chosen by name through `CONNECTORS` and `get_connector()`. `capabilities.py` maps file types to connectors. |
| Chunking | `rag_chunking/` (separate top-level package) | ~400 | Fixed, structure, hierarchical and semantic chunkers, plus the `+metadata` enrichment. Loaded lazily through `registry.py`. |
| Embeddings | `rag_core/embeddings/` | ~60 | Local GGUF and Ollama embedders. |
| Vectors | `rag_core/vectors/` | ~120 | In-memory and Chroma vector stores. |
| Retrieval | `rag_core/retrieval/`, `rag_core/metadata.py` | ~460 + ~200 | Hybrid score (cosine, BM25, acronym, metadata bonus), filters, query expansion, rerank, settings. |
| Generation and judging | `rag_core/generation/`, `rag_core/judging/` | ~340 + ~130 | Prompt building, local, MLX, Ollama and hosted answer models, LLM-as-judge. |
| Evidence | `rag_core/evidence.py`, `csv_evidence.py`, `native.py` | — | Evidence budget, revision checks, pins, table evidence, `respond()`. |
| Tables and big data | `rag_core/tables/*`, `rag_core/bigdata/*`, `rag_core/narrate.py` | ~1,300 + ~560 | Table storage (DuckDB, SQLite, MySQL), query plans, XSD, XML export, text-to-SQL, cell lookup. |
| Orchestration | `rag_core/pipeline.py` (`RAGPipeline`), `rag_core/collection.py` (`RAGCollection`), `config.py`, `index_cache.py` | 334 + 371 | One source, then many sources, behind a single `retrieve()`/`answer()` interface. |
| Datasets and ingest | `rag_core/ingest.py`, `datasets.py`, `dataset_removal.py`, `workspaces.py`, `plan.py`, `rag_core/pipelines/` | 443 + 236 | Scan a folder, plan each file, load, embed and save a dataset, then reopen it. |
| Models and policy | `catalog.py`, `local_models.py`, `policy.py`, `secrets.py`, `tracing.py`, `observability.py` | — | The model catalogue, loaded models, permissions, `.env` loading, spans. |
| Agent | `rag_core/agent/` | ~370 | Workspace agents, routing, the graph view model. |
| Lineage and specification | `rag_core/lineage/`, `rag_core/spec.py` | ~360 + 357 | SQL lineage trees, cell traces, the generated specification. |
| Knowledge | `rag_core/knowledge/` (new) | ~880 | MAS610 ontology, cell lookup, definitions, facts graph. |
| Evaluation and tools | `evaluation.py`, `suite.py`, `suite_run.py`, `benchmark.py`, `chunk_compare.py`, `experiments.py`, `prep/` | — | Question suites, experiments and one-off build scripts, run with `python -m`. |
| Server | `server/` (FastAPI) | ~720 | The REST and SSE API for the new web app: runs, approval checkpoint, replay, design docs. |
| Streamlit UI | `rag_evidence_app/` (app plus 6 pages and 22 helper modules) | ~3,560 | The current user interface. |

The largest top-level files in `rag_core/` add up to about 4,100 lines. `rag_evidence_app/` is the largest single package.

### Dependency diagram

Each arrow means "imports from". Edges are grouped by layer. Imports inside a single layer are not drawn.

```mermaid
flowchart TD
  UI[Streamlit UI<br/>rag_evidence_app]
  SRV[Server<br/>server/]
  AG[Agent]
  EV_T[Evaluation & tools<br/>+ prep]
  DS[Datasets & ingest]
  ORC[Orchestration<br/>pipeline, collection]
  EVD[Evidence]
  GEN[Generation & judging]
  RET[Retrieval]
  META[metadata.py]
  TB[Tables & big data]
  LIN[Lineage & spec]
  KN[Knowledge]
  IC[index_cache]
  CON[Connectors]
  CH[Chunking<br/>rag_chunking]
  EMB[Embeddings]
  VEC[Vectors]
  MP[Models & policy]

  UI --> AG & CH & CON & DS & EV_T & EVD & GEN & IC & LIN & META & MP & ORC & RET & TB & VEC
  SRV --> AG & DS & EV_T & EVD & MP & ORC & RET
  AG --> CON & EVD & LIN & META & MP & TB
  EV_T --> DS & EVD & IC & LIN & MP & ORC & RET & TB
  DS --> CH & CON & IC & META & MP & ORC & TB & VEC
  ORC --> CH & CON & EMB & EVD & GEN & IC & META & MP & RET & TB & VEC
  EVD --> CON & GEN & IC & MP & RET & TB
  GEN --> CH & EV_T & MP & TB
  RET --> CH & META & MP
  META --> CON
  CH --> META
  TB --> CON & EVD & IC & MP
  CON --> MP & TB
  LIN --> TB
  KN --> TB
  IC --> CH & CON & MP
  EMB --> MP
  VEC --> CH

  linkStyle default stroke:#888
  classDef ui fill:#e8f0fe,stroke:#4a6fd0
  classDef cyc fill:#fde8e8,stroke:#c0392b
  class UI,SRV ui
  class TB,CON,EVD,CH,META cyc
```

The red nodes are part of a dependency cycle between layers. They are explained under (c1).

### Module size and coupling (top of each list)

| Largest modules (lines) | | Most imported (fan-in) | | Most importing (fan-out) | |
|---|---:|---|---:|---|---:|
| `rag_core/ingest.py` | 443 | `rag_core.datasets` | 18 | `rag_evidence_app/app.py` | 35 |
| `prep/mas610_docs.py` | 384 | `rag_core.local_models` | 18 | `rag_core/pipeline.py` | 19 |
| `server/runs.py` | 380 | `rag_core.tables.storage` | 15 | `rag_core/collection.py` | 18 |
| `rag_evidence_app/pages/0_Sources.py` | 377 | `rag_core.evidence` | 13 | `pages/4_Evaluation.py` | 18 |
| `rag_core/collection.py` | 371 | `rag_core.index_cache` | 12 | `pages/1_Build_Index.py` | 14 |
| `rag_core/spec.py` | 357 | `connectors.capabilities` | 12 | `rag_core/ingest.py` | 12 |
| `rag_evidence_app/app.py` | 342 | `rag_core.policy` | 10 | `pages/2_Datasets_and_models.py` | 12 |
| `rag_core/pipeline.py` | 334 | `rag_core.catalog` | 9 | `server/app.py` | 9 |

The longest functions are `ask_panel` in `app.py` (162 lines), `review_search` in `review.py` (105), `RAGPipeline.index` (97), `show_result` in `results.py` (92), `parse_job` in `pipelines/parse.py` (89), `table_evidence` in `csv_evidence.py` (83) and `cell_evidence` in `bigdata/cells.py` (81).

---

## (c) Findings

### c1. Cycles

1. **One large cycle at module level runs through the `rag_core` package.** `rag_core/__init__.py` imports `RAGPipeline` eagerly. Modules deep in the stack import siblings with `from .. import tracing` (in `retrieval/__init__.py`, `retrieval/queries.py`, `evidence.py`, `generation/*`, `bigdata/text2sql.py`, `agent/harness.py`). That form makes Python initialise the `rag_core` package first, and initialising the package loads `pipeline`. The result is a strongly connected group of top-level imports: `rag_core` → `pipeline` → `evidence` / `native` / `retrieval` → `retrieval.filters` → `retrieval` → `rag_core`. Lazy imports widen it to `generation.*` and `csv_evidence`. It works only because of import order. Any new top-level import inside that loop can raise `ImportError: cannot import name … (most likely due to a circular import)`. Importing even `rag_core.tracing` loads 20 `rag_core` modules and NumPy.
2. **Connectors and tables depend on each other.** `connectors/csv_large.py` imports `tables.plans`. `connectors/sql_table.py` and `table_text.py` import `tables.storage` and `tables.bulk`. In the other direction, `tables/query.py`, `tables/routing.py` and `tables/storage.py` import `connectors.csv_large`, `connectors.database` and `connectors.db_config`. Shared helpers (`quote_identifier`, `headers`, `OPERATIONS`, `evidence_rows`, `DatabaseConfig`) sit in the connectors package but belong to the table layer.
3. **Evidence and big data depend on each other.** `csv_evidence.py` imports five `tables.*` modules, and `bigdata/cells.py` and `bigdata/source.py` import `rag_core.evidence`.
4. **`rag_chunking` and `rag_core` depend on each other, although they are separate top-level packages.** `rag_core` uses `rag_chunking` throughout. `rag_chunking/strategies/metadata.py` imports `rag_core.metadata`, which imports `rag_core.connectors`. So `rag_chunking` cannot be packaged or tested without `rag_core`.
5. **Judging reaches up into evaluation.** `judging/llm_as_judge.py` imports `rag_core.evaluation` and `bigdata.text2sql.CUT_OFF`, so a model-calling layer depends on an evaluation helper.

### c2. Modules that are too large or mix responsibilities

| Module | Responsibilities mixed together |
|---|---|
| `rag_core/collection.py` (371 lines, fan-out 18) | Source discovery from a folder (`discover_sources`), result diversification, building per-source pipelines, table, native and big-data routing, SQL evidence, revision checks, answer composition. It also re-exports a private alias `_connector_for = capabilities.detect`. |
| `rag_core/ingest.py` (443) | The scan model (`Scan`, `Unit`, `PlanRow`), per-file planning setters (`set_plan`, `set_chunking`, `set_metadata`), table loading, embedding with progress, saving the dataset, the report, and `open_collection()` for reopening a dataset. Planning and execution should be separate. |
| `rag_core/pipeline.py` (334, fan-out 19) | Index cache inspection, embedding loop with checkpoints (`index`, 97 lines), metadata toggling, retrieval, evidence preparation and answering, all for one source. It also contains connector special cases (`pdf_images`/`pdf_text`, `excel`/`csv_small`). |
| `rag_evidence_app/app.py` (342, fan-out 35) | Page layout plus business logic: opening collections, judging, run logging, `evidence_record` serialisation, lineage and specification panels. `ask_panel` alone is 162 lines. It imports 20+ `rag_core` modules directly. |
| `rag_evidence_app/pages/0_Sources.py` (377) | Scan, table, metadata and compare panels, plus the report, in one page script. |

### c3. Where the UI and server reach into internals

Names starting with `_` are private by Python convention. These imports cross a module boundary to use one:

| Where | Private name used | Owner |
|---|---|---|
| `server/app.py:101` (`/api/health`) | `_loaded` (the loaded-model cache) | `rag_core/local_models.py` |
| `rag_evidence_app/collection.py:2` | `_connector_for` (an alias of `capabilities.detect`) | `rag_core/collection.py` |
| `rag_evidence_app/pages/4_Evaluation.py:22` | `_catalog` | `rag_evidence_app/dataset_controls.py` |
| `rag_core/agent/harness.py:15` | `_cell_tables` | `rag_core/bigdata/cells.py` |
| `rag_core/dataset_removal.py:7` | `_directory`, `_index_header`, `_manifest` | `rag_core/datasets.py` |
| `rag_core/experiments.py:23` | `_names` | `rag_core/suite.py` |

Inside `server/`, `runs.py` reaches into `Run._collection`, `Run._rows`, `Run._saved` and `Run._wait_for_decision` from the `Engine` class. That is acceptable inside one module, but those are really engine state.

Connector names are matched as string literals in 56 places in the UI and server, and 132 in `rag_core`. Examples: `"pdf_images"` in `pages/1_Build_Index.py`, and `{"sql_table", "csv_large"}` in `server/runs.py:card`. The checks in `connectors/capabilities.py` (`is_table`, `is_document`, `CSV`, `NATIVE`) exist but are not used everywhere.

### c4. Logic duplicated between the Streamlit app and the new server

| Concern | Streamlit | Server | Also in |
|---|---|---|---|
| Open a dataset or workspace as a `RAGCollection` | `app.py:collection_for` (keyed on session state) | `server/app.py:open_collection` (one cached collection) | `rag_core/ingest.py:open_collection` |
| Turn an evidence row into something to show | `app.py:evidence_record` (audit fields) | `server/runs.py:card` (browser card, `kind` classification) | `rag_evidence_app/results.py` (families and kinds) |
| Run history | `rag_evidence_app/rag_runs.jsonl` via `history.py` | `.rag/runs/*.json` via `runs.py` | two formats; Evaluation reads only the first |
| Judge the answer | `app.py:judge_answer`, `pages/4_Evaluation.py` | not yet: the server run "check" step is separate | `rag_core/judging` |
| List workspaces with agent and readiness | Ask page (`dataset_controls`, `agent_panel`) | `/api/workspaces` | `rag_core/workspaces.py`, `agent/harness.team` |
| Model choices for a scope | `model_controls.py` | `/api/models` | `rag_core/catalog.candidates` |

Retrieval, answering and the agent harness are already shared, because both front ends call `RAGCollection.retrieve`/`answer` and `agent.harness.run`. What is duplicated is the orchestration around them.

### c5. Other observations

- `rag_evidence_app/history.py:28` also reads `ROOT / "rag_runs_base.jsonl"`. That file does not exist. The code handles the missing file, but the fallback looks left over.
- The titles of `docs/CONNECTOR_GUIDE.md`, `docs/LOCAL_INFERENCE.md` and `rag_evidence_app/README.md` still say "V20.9".
- `rag_core/agent/graph.py` imports `Path` without using it. It was left alone because that folder belongs to the manager.
- `pyproject.toml` packages `rag_core*`, `rag_chunking*` and `rag_evidence_app*` but not `server` or `prep`, and `[tool.mypy]` covers only three files.

---

## (d) Recommendations

Ranked by value for effort. Nothing here has been done yet. Several streams depend on these modules, so schedule each change when no one else is editing the module concerned.

| # | Change | Why | Effort | Risk |
|---:|---|---|---|---|
| 1 | **Make `rag_core/__init__.py` lazy.** Use a PEP 562 `__getattr__` that imports `RAGConfig` and `RAGPipeline` on first use. Replace `from .. import tracing` with `from ..tracing import span` (or `from rag_core.tracing import …`). | Breaks the large cycle (c1.1). Importing a small module stops loading the whole pipeline. Removes a whole class of future `ImportError`s. | S (2 files plus about 8 import lines) | Low. Run the full suite plus `AppTest`. |
| 2 | **Add one shared `open_scope(name, model, *, think=None)` in `rag_core/workspaces.py` (or `datasets.py`).** It returns a `RAGCollection` for a dataset or a workspace. Have `server/app.py`, `app.py:collection_for` and `ingest.open_collection` call it, each keeping only its own caching. | Three copies of the same code today (c4). The server and the UI could open different sources for the same name. | S–M | Low to medium. Workspace member filtering must stay the same. |
| 3 | **Move shared table helpers out of `connectors/`** into `rag_core/tables/sql.py`: `quote_identifier`, `DatabaseConfig`/`mysql_settings`, `csv_large.headers`, `OPERATIONS`, `evidence_rows`. Connectors then import tables, never the other way. | Breaks the connectors ↔ tables cycle (c1.2) and gives the table layer one home. | M | Medium. Many importers. Keep re-exports in the old places for one release. |
| 4 | **Add one evidence serialiser in `rag_core/evidence.py`.** For example, `evidence_view(row, *, full=False)` returning the classified `kind`, the location and the scores. Build `app.py:evidence_record` and `server/runs.py:card` on top of it. Also move the run-history writer to `rag_core/runs.py`, so both front ends write one format and Evaluation can read server runs. | Removes the duplication in c4. The web app and Streamlit then show the same kinds and scores. | M | Low. The output shapes are tested in `test_server.py` and `test_app.py`. |
| 5 | **Replace cross-module private imports with public functions:** `local_models.loaded_models()`, `datasets.manifest(name)`/`dataset_dir(name)`, `bigdata.cells.cell_tables()`, `suite.question_names()`, and in `app/collection.py` import `capabilities.detect` directly. | Makes the contracts in c3 explicit. Today a rename inside `datasets.py` silently breaks `dataset_removal.py` and the server health check. | S | Low |
| 6 | **Split `rag_core/ingest.py`** into `ingest/scan.py` (the scan model and planning setters) and `ingest/run.py` (load, embed, save, report), keeping `ingest/__init__.py` re-exports. | Separates planning from execution (c2). The Sources page and the server's future "build" endpoint can share the planner. | M | Medium. The Sources page and `test_ingest.py` touch many setters. |
| 7 | **Split `RAGCollection`:** move `discover_sources` to `ingest`, and table, big-data and SQL evidence to an `EvidenceRouter` in `csv_evidence.py`/`bigdata`. Keep `RAGCollection` as the composition root. | Brings fan-out down from 18 and makes each evidence route testable alone. | M–L | Medium to high. This is the hot path for every question, so add before-and-after retrieval checks with `python -m rag_core.suite_run`. |
| 8 | **Thin out `rag_evidence_app/app.py`.** Move judging, run logging and `evidence_record` behind rag_core services (see 2 and 4), and split `ask_panel` into question, evidence and answer helpers. | Fan-out 35 means many unrelated changes all touch this file. | M | Medium. Cover it with `AppTest` first. |
| 9 | **Move `metadata.py` hints out of `rag_core`** or into `rag_chunking`, so `rag_chunking` no longer imports `rag_core` (c1.4). Move `CUT_OFF` from `bigdata.text2sql` and the evaluation helper used by the judge into a small shared module (c1.5). | Lets `rag_chunking` stand alone and keeps the judge below evaluation. | S–M | Low |
| 10 | **Use connector checks instead of string literals.** Use `capabilities.is_table/is_document/NATIVE` and add `is_pdf(source)` and `renders_images(source)`. Add an import-cycle test in `tests/` that fails on new cycles. | Stops the 188 connector string literals from drifting apart, and keeps the gains from 1 and 3. | S (test), M (literals) | Low |

**Suggested order:** 1 → 5 → 2 → 4 → 10 (the cycle test) can each be done in about a day and carry low risk. Do 3, 6, 7 and 8 one at a time afterwards, each with a full test run and a `suite_run` comparison.

### How to reproduce

The scripts used for this review are in the session scratchpad, so they may not survive a reboot. Each is a few lines of `ast` code:

- Import graph: parse every module, collect the targets of `Import`, `ImportFrom` (resolving relative levels) and `import_module("…")` calls that are inside the project, then run Tarjan's strongly connected components over the graph to find cycles.
- Dead names: count every module-level function, class and method name across all `.py`, `.md`, `.ts`, `.tsx`, `.json` and `.mjs` files. A count of 1 means it is defined and never used. Then exclude decorator-registered handlers.
- Private use: report any `from X import _name`, and any `obj._attr` where `obj` is not `self` or `cls`.
