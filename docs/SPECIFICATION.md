# Knowledge Compass: specification

Written for: engineers and analysts who will reuse this as a reference design for a local RAG project.

Status of each item is in [RAG_PROJECT_TRACKER.xlsx](RAG_PROJECT_TRACKER.xlsx). How to use the app is in [USER_GUIDE.md](USER_GUIDE.md).

## 1. Purpose

Answer questions about one project's curated artefacts (reports, specifications, data, notes) with citations a person can check, running entirely on one machine. It is also a teaching codebase: each choice is measured and recorded in [RAG_LEARNING_LOG.md](RAG_LEARNING_LOG.md).

## 2. Principles

1. **Meaning is embedded, numbers are queried.** Prose and typed text are chunked and embedded. Counts, filters and joins are answered with SQL.
2. **Curate before input.** The app does not parse arbitrary formats. People convert XML, XSD, JSON, database tables and code to CSV, Excel or Parquet first.
3. **The user decides, the app recommends.** Chunking, database or chunks, and metadata tags are proposed with evidence and can be changed per file.
4. **One folder is one project.** Files link through shared keys and a glossary.
5. **Local and private.** Local models, local files, no training on your data. Credentials never reach an index, prompt or answer.
6. **Measure, then tune.** Change one thing, re-run the question set, keep what improves the numbers.

## 3. Scope

| In | Out |
| --- | --- |
| PDF (text and page images), PowerPoint, Markdown | Reading XML, XSD, JSON or code directly (convert first) |
| Excel (many tabs), CSV, Parquet | Editing the source files |
| Questions, evidence, answers, review, scoring | Multi-user hosting and sign-in |
| Local Qwen3 models (embedding and answer) | Hosted models by default (optional, see requirements/hosted.txt) |

## 4. Input contract

| Format | Becomes | Limits |
| --- | --- | --- |
| PDF, PowerPoint, Markdown | Chunks (page, slide or section aware), embedded | Scanned PDFs need OCR first |
| Excel, CSV | A DuckDB table **and**, up to 100,000 rows, narrated chunks. Over 2,000 rows only typed-text columns plus the first column are narrated | Narration stops at 100,000 rows (`RAG_TABLE_TEXT_ROWS`) |
| Parquet | A DuckDB table only | None |
| `glossary.md`, `<file>.glossary.md` | Business meaning given to the SQL writer, and narrated as a document | 6,000 characters per glossary |
| `<file>.narrate.txt` | Columns to narrate for that table | Optional |

## 5. Build

A build has three stages, each runnable on chosen files: **scan** (plan, nothing written), **load** (data files into DuckDB), **embed** (chunk and embed documents). `ingest()` runs all three with defaults.

Per file the user can set:
- **Use** (data files): database + chunks, database only, chunks only. Default from size. A warning shows the embedding estimate (about 0.005 s per row).
- **Chunking** (documents): fixed (default), structure, hierarchical, semantic, each with metadata. Stored on the dataset member; one index per strategy.
- **Metadata** (documents): title, type, period. Proposed by rules; corrections are stored and change the embedded text.

Compare mode builds each chosen strategy in a scratch cache and reports recall@1/3/5, precision@3/5, rank score and time on a question file. Fixed is kept unless another strategy beats it by more than 0.1 recall@3 without losing rank score.

## 6. Retrieval

Score per passage: semantic similarity + 0.35 BM25 + 0.75 acronym match + 0.8 metadata bonus (period and document type named in the question). The top results are limited so no file supplies more than half and narrated table rows no more than two thirds. A reranker was tested and rejected.

## 7. Structured questions

A question whose words match table or column names triggers text-to-SQL. The tables of the matching files **plus every file sharing a column with them** (up to 8 tables) are exposed in one DuckDB. The model writes one SELECT or WITH query; it is checked (single statement, forbidden words, 50 rows) with one retry, then shown as SQL plus a result table, and its result is one evidence item for the answer.

## 8. Answering

- Evidence items carry ids; the answer cites them. Database rows and the SQL are shown by the app, so the answer only summarises them.
- Budgets with the local model: context 12,288 tokens shared by prompt, evidence, thinking and answer; answer budget 1,536 tokens (3,072 with thinking). Large data never enters the prompt: schema, three sample rows and at most 50 result rows do.
- **Specified, not yet built:** three styles (Quick answer, Elaborated answer with multi-step and thinking, Exact excerpts) and removal of the older structured-only lookup.

## 9. Evaluation

A question has an id, text, tags and expected facts and/or sources. A run reports whether the expected source was retrieved and whether the answer contains every expected fact. The same code runs from the Evaluation page (question file mode), the command line (`rag_core.suite_run`) and the chunk compare. Reference sets: acme, fixtures, biochem, mas610, jsons, chunking_mas610, chunking_demo.

## 10. Non-functional

| Topic | Requirement | Today |
| --- | --- | --- |
| Privacy | No external calls; credentials dropped at parse time | Met |
| Build speed | Embedding is the limit (about 9,000 tokens a second; batching does not help) | 80,000 typed rows about 7 minutes of embedding |
| Rebuilds | Unchanged files reuse saved indexes; corrected metadata or a new strategy gets its own index | Met |
| Safety | SQL is read-only and single statement; deletions show a plan first | Met |
| Accessibility | Labels, alt text on tables, sentence case, no WCAG claim | Followed |
| Tests | Pure functions take their model as an argument | 167 tests, ruff clean |

## 11. Known limits

- Two chunking_demo policy questions still lose to narrated ticket rows (see tracker, Retrieval).
- Older datasets (acme, fixtures, jsons) were built before every table went into the database; rebuild before relying on them.
- The input contract is documented but the app does not yet refuse XML or JSON.
- Answer styles are as in section 8 until the redesign is built.
- Code understanding (Spark, Scala via a graph file) is planned, not built.

## 12. Acceptance

A project is ready when: the folder builds with no file needing attention; every table has a deliberate *Use*; metadata tags are accepted or corrected; the question file scores the agreed pass rate; and an exact question and a meaning question both return cited answers.
