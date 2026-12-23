# Developer notes

A map of the code for anyone learning from it or extending it. The [README](../README.md) explains what the system does; this explains where each part lives and how to change it.

## One idea, two paths

Data that **means something** is narrated, chunked and embedded. Data you **filter or total** stays a table and is asked in SQL. [`rag_core/bigdata/routing.py`](../rag_core/bigdata/routing.py) makes that decision per file; the threshold is `RAG_SQL_ROWS` (default 100,000 rows).

```
folder ─► ingest ─► choose files ─► route ─┬─ narrate ─► chunk ─► metadata prefix ─► embed ─► index
                                           └─ big     ─► DuckDB views + glossary ─────────► text-to-SQL at question time
```

## Modules

| Area | Files | Read this for |
| --- | --- | --- |
| Entry | [ingest.py](../rag_core/ingest.py) | one call from folder to dataset: `ingest(folder, name)` and `open_collection(name)` |
| Connectors | [connectors/](../rag_core/connectors/) | one reader per file type. A reader has `read_pages(path)` and returns pages with `text`, `location`, optional `fields` |
| Narration | [narrate.py](../rag_core/narrate.py) | XSD and XML rows to one sentence each, with hidden metadata |
| Metadata | [metadata.py](../rag_core/metadata.py) | document title, type and period, page headings, question hints, citation labels |
| Chunking | [rag_chunking/](../rag_chunking/) | fixed, structure, hierarchical, semantic; `+metadata` adds the hidden prefix |
| Search | [retrieval/](../rag_core/retrieval/__init__.py) | dense cosine, BM25, acronym match, metadata bonus, optional reranker |
| Big data | [bigdata/](../rag_core/bigdata/) | `store.py` (files to DuckDB views), `text2sql.py` (guarded query), `source.py` (evidence row) |
| Pipelines | [pipelines/](../rag_core/pipelines/) | Spark job JSON to seven tables plus narrated Markdown (see below) |
| Collection | [collection.py](../rag_core/collection.py) | one object over all sources: `index()`, `retrieve()`, `answer()` |
| Scoring | [suite.py](../rag_core/suite.py), [suite_run.py](../rag_core/suite_run.py), [benchmark.py](../rag_core/benchmark.py) | question files, source and fact checks, Markdown reports |
| UI | [rag_evidence_app/](../rag_evidence_app/) | Streamlit pages. `pages/0_Sources.py` is the simple path |

## Spark pipeline job files

`python -m rag_core.pipelines <folder> --out <folder>` parses job files into `pipeline_jobs`, `sources`, `steps`, `columns`, `edges`, `tables` and `sequence`. A folder is a module and `<module>.properties` gives the run order. `ingest()` does this automatically when it finds job files: the tables become one text-to-SQL source with a built-in glossary ([build.py](../rag_core/pipelines/build.py)), and each job becomes a narrated Markdown file whose front matter carries module, job and tables as hidden metadata.

- Credentials (`user`, `password`, tokens, and `user:pass@` in URLs) are dropped while parsing and never reach a table, a document or a prompt.
- Key spelling drift (`derivedDfPipelineMappingMP`, `derivedDfPipelineJoinSrcMap`, `tgtDFsOptionMP`) is accepted and reported per file in `jobs.issues`.
- Expressions, filters, join conditions and SQL are stored exactly as written. Plain-words text is built from them by templates, so names are never paraphrased.

## Where metadata comes from

See the table in the README. In code: `document_metadata()` and `enrich_pages()` run once per file in [pipeline.py](../rag_core/pipeline.py); `prefix()` is added to the embedded text by [metadata strategy](../rag_chunking/strategies/metadata.py); `metadata_bonus()` is applied in `hybrid_search()`; `cite_label()` builds citations in the UI.

## Rules we follow

- **Cache keys include reader versions.** If a reader's output changes, bump its entry in `READER_VERSIONS` ([index_cache.py](../rag_core/index_cache.py)) or old indexes keep serving old text.
- **One bad file never stops a build.** `RAGCollection.index()` records the error for that file and goes on; `ingest()` shows it as a note.
- **Models are arguments.** `text2sql.ask()` takes a `complete` function, so tests use a fake and need no model.
- **Never answer from a guess about the query.** The SQL guard allows one `SELECT` or `WITH`, rejects file and system functions, caps rows and retries once with the database's error.
- **Generated files live in `.rag/`.** Nothing generated goes in the project root.

## Add a file type

1. Write `rag_core/connectors/<name>.py` with a class that has `read_pages(path)`.
2. Register it in `connectors/__init__.py` (`CONNECTORS`, `FACTORIES`) and `capabilities.py` (extensions, access type).
3. Add a test in `tests/` and a small file in `data/fixtures/` with a question in `data/questions/fixtures.json`.

## Tests

`python -m pytest tests` runs without any model. Anything that needs the embedding or answer model is run through `python -m rag_core.suite_run`.

See also: [Chunking guide](CHUNKING_GUIDE.md) · [Connector guide](CONNECTOR_GUIDE.md) · [Local models](LOCAL_INFERENCE.md) · [Database setup](DATABASE_SETUP.md) · [Learning log](RAG_LEARNING_LOG.md)
