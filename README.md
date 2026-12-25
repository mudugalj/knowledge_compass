# Knowledge Compass

A local, private RAG workbench for learning how retrieval-augmented generation really works. Point it at a folder of PDFs, slides, Markdown, Excel, CSV and Parquet, ask a question, and get an answer with citations you can click. Everything runs on your machine.

**Version 1.0** · Python 3.12 · local models (Qwen3 by default) · DuckDB for data · repo `mudugalj/knowledge_compass` (branch `mas610` for the MAS610 assistant)

**New here?** Follow [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md): where to keep source files, creating
embeddings, workspaces, and fine-tuning step by step.

## Two apps, one engine

| App | For | Start | Code |
| --- | --- | --- | --- |
| **Streamlit workbench** | **Every workspace.** Build datasets, embed, group workspaces, ask, evaluate | `python run_local.py` → http://127.0.0.1:8501 | `rag_evidence_app/` |
| **MAS610 chat** (React + FastAPI) | The MAS610 workspace only: chat with follow-ups, routing to assistants, judge, trace | `python -m server` → http://127.0.0.1:8010 | `server/`, `web/` |

Both share `rag_core/`, the datasets and the workspaces. Datasets and workspaces are managed in Streamlit; the chat
only reads them. MAS610 documents: [docs/MAS610_README.md](docs/MAS610_README.md).

## Prerequisites

| Need | Version or size | Why |
| --- | --- | --- |
| macOS on Apple Silicon (tested), or Linux | 16 GB RAM minimum; 48 GB on the development Mac | Local models run in memory |
| Python | 3.12 | The engine and both apps |
| Disk | About 20 GB | Models in `.models/` (about 15 GB), indexes in `.rag/` |
| Embedding model | `.models/Qwen3-Embedding-0.6B.gguf` | Turns text into vectors |
| Answer model | `.models/Qwen3-8B.gguf` (optional: `.models/Qwen3.5-4B`) | Answers, writes SQL, judges |
| Node.js | 20 or later, **build only** | Builds the MAS610 chat once (`web/dist`) |
| MLX (`mlx-lm 0.32.2`, `mlx 0.33.0`) | Apple Silicon only, optional | The fine-tuned MAS610 adapter and training |
| Git and the GitHub CLI (`gh`) | Any recent version | Clone and push |

Nothing else is needed: no database server (DuckDB is embedded), and no internet once the models are on disk.
Hosted models are refused unless `RAG_ALLOW_HOSTED_ANSWER=1` or `RAG_ALLOW_HOSTED_JUDGE=1` is set.

## Quick start

```bash
git clone https://github.com/mudugalj/knowledge_compass.git ~/Documents/knowledge_compass
cd ~/Documents/knowledge_compass
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements/local.txt -r requirements/server.txt
# copy the model files into .models/ (see Prerequisites)

python -m unittest discover -s tests       # should end with OK
python run_local.py                        # Streamlit, all workspaces: http://127.0.0.1:8501

cd web && npm install && npm run build && cd ..
python -m server                           # MAS610 chat: http://127.0.0.1:8010
```

Six steps, in the app (the full walk-through is in [docs/USER_GUIDE.md](docs/USER_GUIDE.md)):

1. **Prepare** one folder per project: PDF, PowerPoint, Markdown, Excel, CSV or Parquet. Convert XML, XSD, JSON and database tables first. Optionally add a `glossary.md` that says how the files link.
2. **Sources** · paste the folder path, press **Scan and choose** (or **Build all** for the defaults).
3. **Choose** per table: database, chunks or both. Per document: chunking strategy (compare first if unsure) and metadata tags (accept or correct).
4. **Load** the tables and **Embed** the documents. A live table shows each file's progress.
5. **Ask** · pick the dataset and the answer (and optional judge) model, type a question, press **Find evidence**, untick anything you distrust, press **Generate answer**. Every claim is cited.
6. **Evaluation** · run a question file with known answers, or review the last answer claim by claim.

Or from the command line, with no UI:

```bash
python -m rag_core.suite_run data/acme data/questions/acme.json          # build, ask every question, score, report
python -m rag_core.suite_run data/mas610 data/questions/mas610.json --no-answer   # retrieval only: fast, no model
```

| Read this | For |
| --- | --- |
| [docs/MAS610_README.md](docs/MAS610_README.md) | **The MAS610 assistant** (React chat): run, deploy in the organisation, test. With [learning guide](docs/MAS610_LEARNING_GUIDE.md) and [work log](docs/MAS610_WORK_LOG.md) |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Step-by-step use, and what to do when something looks wrong |
| [docs/SPECIFICATION.md](docs/SPECIFICATION.md) | What the system is, its input contract, behaviour and limits |
| [docs/RAG_PROJECT_TRACKER.xlsx](docs/RAG_PROJECT_TRACKER.xlsx) | What was built, in what order, what is done and what is next |
| [docs/RAG_LEARNING_LOG.md](docs/RAG_LEARNING_LOG.md) | The experiments behind every default |
| [docs/MAS610_RELIABILITY_GUIDE.md](docs/MAS610_RELIABILITY_GUIDE.md) | Exact answers for taxonomy, specifications, data points and logic; chunking per document; fine-tuning advice; step-by-step guide |

## The one rule

> If data **means something**, narrate it, chunk it and embed it.
> If you need to **filter or total** it, keep it as a table and ask it in SQL.

| File | What happens | Why |
| --- | --- | --- |
| PDF, PDF with images, Markdown, PowerPoint | Chunked, embedded, hybrid search | Prose is read for meaning |
| Excel or CSV (up to 100,000 rows) | Both: **loaded into DuckDB** for counts, filters and joins, **and** narrated per row range. Past 2,000 rows only the typed-text columns (plus the first, as the anchor) are narrated | Open questions cite rows; precise ones query them |
| XSD and small XML (today still readable; the contract is to convert them first) | Converted to rows, then **one sentence per element, type and value**, with hidden metadata | "What type is element X?" is a meaning question |
| Large Excel, CSV or XML (over 100,000 rows or lines) | Converted to CSV, loaded in DuckDB, **text-to-SQL** | Transactions are for sums and filters, not reading |
| Parquet (any size) | DuckDB reads it directly, **text-to-SQL** | Same |
| Spark pipeline JSON (today still readable; the contract is to convert it first) | Parsed into 7 tables **and** narrated per job and step, see below | Needs exact lists and plain-words meaning |
| Code (Python, Java, Scala) | Parsed with tree-sitter, one chunk per function or class | Outside the curated contract; the retired Advanced index page still holds it |

**You decide per table.** On the Sources page every data file has a *Use* dropdown: *Database + chunks*, *Database only* or *Chunks only*. The size rule only sets the default. A table converted from JSON may read better as text however long it is; a long embedding run is flagged with an estimate (about 3 minutes for 30,000 rows, 7 for 80,000). To narrate chosen columns, list them in `<file>.narrate.txt`.

**Workspaces.** Group datasets under *Datasets & models* and ask across all of them; indexes are reused. Table queries run per dataset.

**One project, many files.** Put everything for one project in one folder and build it once. Files link through shared keys, so one question can use several of them: text-to-SQL sees every table that shares a column with the tables the question is about and can join them. Tell it how the files link in a `glossary.md` in the folder (keys, joins, column meanings): see `data/chunking_demo/glossary.md`. A single PDF works the same way, with nothing else needed.

**Inputs are curated first.** The app takes PDF, PowerPoint, Markdown, Excel (many tabs), CSV and Parquet. Convert XML, XSD, JSON and database tables before they come in (`prep/` has the MAS610 example).

Change the threshold with `RAG_SQL_ROWS`. Put a glossary next to a data file (`orders.glossary.md`) and the SQL writer reads it: that is where business meaning belongs.

## How a question is answered

```
question
  ├─ embed ─► dense cosine ─┐
  ├─ BM25 whole words ──────┼─► score ─► + metadata bonus ─► top-k ─► answer with [citations]
  ├─ acronym match ─────────┘
  └─ big data? ─► text-to-SQL ─► guarded read-only query ─► rows as evidence
```

`score = semantic + 0.35 × word match + 0.75 × acronym + 0.8 × metadata`. Weights are environment settings (`RAG_W_LEXICAL`, `RAG_W_ACRONYM`, `RAG_W_METADATA`). An optional cross-encoder reranker exists (`RAG_RERANKER`) and is **off**: in our tests it lowered accuracy, so measure before you turn it on.

### Metadata: derived by rules, hidden from answers, used for retrieval

Every chunk carries the fields below. They are embedded as a short hidden prefix, used to rank, and used to write readable citations (`Board Report 2025Q2 · p. 2 · Regional position`). Nothing is guessed by a model.

| Level | Field | Derived from |
| --- | --- | --- |
| Document | `title` | front matter, else first heading of page 1, else the file name |
| | `doc_type` | keywords in the file name and title: policy, notice, report, schema, lecture, data… |
| | `period` | `2024Q3`, `Q3 2024`, `2024` found in the name, title or first page |
| Section | heading | first short line of a PDF page or slide, Markdown heading trail, code symbol path |
| Format | sheet and row range, XML path, element, type, line range, page, slide | the connector, exactly |

A question that names a period or a kind of document ("…in 2024Q3", "what does the policy say") scores higher on chunks whose metadata agrees, and lower on chunks about a different period. Code is in [rag_core/metadata.py](rag_core/metadata.py); one function per rule.

For SQL, the metadata is the **schema, three sample rows, the row count and your glossary file**, given to the model with the question. The generated query must be a single `SELECT`: file functions, writes and multiple statements are rejected, and a failed query is retried once with the database's own error message.

### Spark pipeline JSON: tables for exactness, narration for meaning

A folder of pipeline job files (`variablesMP`, `connectionDetailsMP`, `srcDFsOptionsMP`, `derivedDfPipeline…`, `outputDfPipeline`, `tgtDFsMP`…) is detected by its keys and handled in two ways at once. Sub-folders are treated as modules, and `.properties` files give the run order.

| Part | What it is | Used for |
| --- | --- | --- |
| Tables in DuckDB | `jobs`, `sources`, `steps`, `columns`, `edges`, `tables`, `sequence` (loaded as `pipeline_*`), plus a glossary with example queries | Exact, complete answers: "every definition of `outstanding_amount`, by module" |
| Narration | One Markdown document per job: plain words for each source and step, naming joins, filters, groupings and transformations, with column names kept as written | Chunked and hybrid-searched; first contact with a question |

A question first finds the relevant jobs and steps through narration, then the SQL tool returns the exact rows. The same column name with different logic in different modules is listed separately. Only the narration is embedded. The tables are never embedded or sent to a model whole.

- **Credentials are dropped when the file is parsed** (`user`, `password`, tokens, `user:pass@` in URLs). They never reach a table, an index, a prompt or an answer, and a question asking for a password is refused.
- Key variants are accepted and reported per file, for example `derivedDfPipelineMappingMP` for `…MappingMap`.
- Build the tables on their own: `python -m rag_core.pipelines <folder> --out <dir> [--format csv|parquet]`.
- Code: [rag_core/pipelines/](rag_core/pipelines/). Generated files go under `.rag/pipelines/<dataset>/`.

## Sources and Evaluation

**Sources** is where you build: scan a folder, choose per file what happens (database, chunks or both; chunking strategy; metadata tags), compare chunking strategies on questions with known answers, then Load and Embed. The *Review metadata tags* panel shows the title, type and period proposed for each document; accept them or correct them.

**Evaluation** is for checking quality, not for a quick test of one file. Use it after you have built a dataset:
- *Latest answer*: review the last answer claim by claim against its evidence, by hand or with the judge model.
- *Reference questions*: keep a checklist of expected facts and sources per dataset.
- *Question file*: run a whole JSON file of questions with known answers against a dataset and see which ones pass (retrieval only is fast; with answers it also checks the facts). The same run from a terminal: `python -m rag_core.suite_run <folder> <questions.json>`.

**Datasets & models** holds the model choices, index upkeep (status, refresh, rewrite, clear metadata) and dataset deletion.

## Try the examples

`data/` holds six ready-made cases, with question files in `data/questions/`:

| Folder | What it tests | Questions |
| --- | --- | --- |
| `data/acme/` | **A connected case.** Multi-tab Excel, quarter-on-quarter results in Markdown, Excel and PDF, a policy PDF, and 151,200 orders in Parquet. One question often needs several of them. Regenerate with `python data/acme/generate.py` | 17 |
| `data/mas610/` | A regulatory reporting kit: notices, FAQs, CSV reference tables, XSD and sample XML | 62 |
| `data/biochem/` | A 480-slide lecture PDF | 28 |
| `data/jsons/` | 15 sample Spark pipeline jobs in 5 modules (53 sources, 167 steps, 4,988 columns), with run-order files | 14 |
| `data/fixtures/` | One small file of each type, with known answers | 12 |
| `data/chunking_demo/` | **One linked project.** 80,000 typed incident tickets (Excel), 30,000 change requests (CSV), daily service levels (Parquet), a policy PDF, a review deck and a `glossary.md` that says how they join. Regenerate with `python data/chunking_demo/generate.py` | 18 |

A question file lists the expected sources and facts, so a run says **Sources found 15/15 · answers correct 17/17** (acme; `jsons` scores 13/13 and 14/14) and writes a Markdown report. Add your own: copy the JSON shape in `data/questions/acme.json`.

## Folder structure

The project lives in `~/Documents/knowledge_compass` (moved from `~/Documents/Codex/2026-12-21/or/work` on
25 Dec 2026). Every code file, down to the file, is listed in [docs/CODE_STRUCTURE.md](docs/CODE_STRUCTURE.md).

```
knowledge_compass/
├── rag_core/               the engine, shared by both apps (no UI code)
│   ├── ingest.py             scan, load, embed; per-table and per-file choices
│   ├── retrieval/            hybrid search, rarity weighting, synonyms, profiles, settings
│   ├── bigdata/              tables in DuckDB, text-to-SQL with guards
│   ├── connectors/           one reader per file type
│   ├── agent/                lead agent, assistants, routing (harness.py)
│   ├── knowledge/            MAS610 knowledge layer: taxonomy, ontology, metrics, facts graph
│   ├── lineage/              cell lineage: load, trace, reconcile (L4 report … L0 source)
│   ├── generation/           local and hosted models, prompts
│   ├── judging/              LLM-as-judge: answer and context
│   └── tracing.py            every step as a timed span
├── rag_chunking/           chunking strategies: fixed, structure, hierarchical, semantic, metadata
├── rag_evidence_app/       Streamlit workbench (all workspaces)
├── server/                 FastAPI API for the MAS610 chat (runs, live events, saved runs)
├── web/                    React chat for MAS610 (Vite, TypeScript); web/dist is the build
├── prep/                   converters that curate raw files before they come in (MAS610 examples)
├── finetune/               MAS610 adapter: data builder, leakage filter, configs, evaluation, reports
├── data/
│   ├── <project>_raw/        files as received (e.g. mas610_raw/)
│   ├── <project>/            curated inputs the app reads (e.g. mas610/, acme/, biochem/)
│   ├── mas610_kl/            knowledge layer: rules, metrics, synthetic records
│   ├── mas610_lineage/       sample lineage per return, cell_id → XML cell map
│   ├── agents/               agent definitions (lead, Cell Explainer, Cell lineage, Spec writer)
│   ├── questions/            question files with known answers
│   └── lineage/              loaded lineage assets (git ignores it: real queries stay local)
├── docs/                   guides: GETTING_STARTED, USER_GUIDE, FAQ, MAS610_* and design notes
├── tests/                  unittest suite (python -m unittest discover -s tests)
├── models.json             which models exist, their roles and scopes
├── retrieval_profiles.json retrieval settings per workspace
├── plan.md, spec.md        design plan and phase 1 specification
├── .models/                model files (not in git)
├── .rag/                   generated: indexes, datasets, tables, runs (not in git)
├── .venv/                  Python environment (not in git)
└── .env                    secrets (not in git, never shared)
```

Generated files never go in the project root. `.rag/` holds the vector indexes (`rag_index_*.json`), saved
datasets, imported tables and converted big-data files. Set `RAG_INDEX_DIR` to put it elsewhere.

Index names include a hash of each source file's absolute path. **Moving the project folder** therefore needs
`.rag` re-pointed, or every dataset will be rebuilt. The move on 25 Dec was re-pointed this way, and a backup was
kept.

## Measure before you tune

```bash
python -m rag_core.benchmark "My dataset" --k 5      # recall@k and MRR from saved reference questions
python -m rag_core.suite_run <folder> <questions.json> --report report.md
```

Change one thing (chunking, encoder, weights, metadata), run again, keep what improves the numbers. [docs/RAG_LEARNING_LOG.md](docs/RAG_LEARNING_LOG.md) records the experiments behind today's defaults: one chunk per slide beat semantic chunking, Qwen3-0.6B matched a 7B code encoder on prose, and a reranker hurt.

## Tests and style

```bash
python -m pip install -r requirements/dev.txt
python -m pytest tests
ruff check .
```

Modules are small, typed where it helps, and take their model as an argument so tests run without one (`text2sql.ask(question, db, tables, complete)`).

## More

[User guide](docs/USER_GUIDE.md) · [Specification](docs/SPECIFICATION.md) · [Project tracker](docs/RAG_PROJECT_TRACKER.xlsx) · [Chunking guide](docs/CHUNKING_GUIDE.md) · [Connectors](docs/CONNECTOR_GUIDE.md) · [Local models](docs/LOCAL_INFERENCE.md) · [Database setup](docs/DATABASE_SETUP.md) · [Developer notes](docs/DEVELOPER_NOTES.md)

Optional: MySQL, SQLite and DuckDB schema connectors, MAS 610 product-family tools, Anthropic as a hosted answerer or judge (`requirements/hosted.txt`), Chroma as a vector store (`requirements/chroma.txt`).
