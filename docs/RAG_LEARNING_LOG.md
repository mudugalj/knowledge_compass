# RAG learning log · 2026-12-22 and 2026-12-23

A record of the review and refinement session: what we checked, what we changed, what we measured and what each result teaches. Sections 5a–5d came from one-off experiment scripts that have since been removed; the numbers stay as a record. Sections 5e onward are reproducible with `python -m rag_core.suite_run` (see section 8).

## 1. The idea in one paragraph

RAG = **retrieve** the passages most likely to answer a question, then let a model **answer only from them**, with citations. Answer quality is capped by retrieval quality, so we measure retrieval first and tune one thing at a time.

```
question → embed → dense (cosine) + BM25 (words) + acronym match → score → [optional rerank] → top-k → answer + citations
```

## 2. Starting assessment

- Code was healthy: 65 tests and `ruff` passed. Layering is clean (connectors, chunking, embeddings, vectors, retrieval, generation, judging).
- Problems found: keyword score was a substring check ("art" matched "article"), weights were guesses, nothing measured whether a change helped, five pages and many modes cluttered the UI, and the README was a version history.

## 3. What changed

| Area | Change | Where |
| --- | --- | --- |
| Retrieval | BM25 on whole words; numpy cosine; weights via `RAG_W_LEXICAL`, `RAG_W_ACRONYM` | `rag_core/retrieval/__init__.py` |
| Reranking | Optional cross-encoder, off unless `RAG_RERANKER` is set | `rag_core/retrieval/rerank.py` |
| Measurement | `python -m rag_core.benchmark "<dataset>" --k 5` prints recall@k and MRR from your saved reference questions | `rag_core/benchmark.py` |
| Ask page | Answer style and search settings merged into one **Options** expander; metrics collapsed | `rag_evidence_app/app.py` |
| Navigation | Ask, Index, Evaluation, plus a **More** menu (Datasets & models, FAQ) | `rag_evidence_app/workspace.py` |
| Docs | README is a quickstart; the old one is `docs/DEVELOPER_NOTES.md` | `README.md` |
| Bug fixed | Importing `rerank.py` shadowed the `rerank()` function and broke search. Renamed to `rerank_rows`, test added | `rag_core/retrieval/__init__.py` |

Tests: 73 pass. A backup of the original is `or/work_backup_2026-12-22` (without the 41 GB `.models`).

## 4. Metrics, plainly

- **recall@k**: of the places that hold the answer, what share appeared in the top k results.
- **MRR**: average of 1 ÷ (rank of the first correct result). 1.0 = always first.
- A "location" is a page or section, so several chunks from one page count once.

## 5. Experiments and results

Test data: **MAS610** (one Markdown guide, 21 chunks, 17 questions) and **Biochem** (480-slide lecture PDF, 487 chunks, 26 questions). Questions and expected locations were written by Claude from the document; edit them under Evaluation.

### 5a. Keyword scoring and weights (recall@3 / MRR@3)

| Setup | MAS610 | Biochem |
| --- | --- | --- |
| Old substring scoring | 0.71 / 0.62 | 0.83 / 0.86 |
| **BM25, weight 0.35 (default)** | 0.71 / 0.60 | **0.89 / 0.90** |
| BM25, weight 0.7 | 0.71 / 0.60 | 0.86 / 0.86 |
| No keyword term | 0.77 / 0.64 | 0.86 / 0.82 |

Lesson: keywords help when questions use the document's own words (Biochem) and add nothing on a small, templated document (MAS610).

### 5b. Reranker (`BAAI/bge-reranker-base`)

| | MAS610 | Biochem |
| --- | --- | --- |
| Without | 0.71 / 0.60 | 0.89 / 0.90 |
| With | 0.59 / 0.53 | 0.73 / 0.74 |

Lesson: a reranker is not automatically better. Slide text is fragmentary and the general model reordered good results badly. Left off.

### 5c. Embedding model, Biochem (recall / MRR)

| | k=1 | k=3 | k=5 | Index time | Vector size |
| --- | --- | --- | --- | --- | --- |
| **Qwen3-Embedding-0.6B** | 0.71 / 0.85 | 0.89 / 0.90 | 0.96 / 0.91 | 12 s | 1,024 |
| Qodo-Embed-1-7B | 0.64 / 0.77 | 0.86 / 0.86 | 0.94 / 0.87 | 67 s | 3,584 |

Lesson: bigger is not better. Qodo is tuned for code, so it gives no gain on lecture text and costs more. Retry it on a code dataset.

### 5d. Chunking strategy, Biochem, Qwen3 (recall / MRR)

| Strategy | Chunks | Avg size | k=1 | k=3 | k=5 |
| --- | --- | --- | --- | --- | --- |
| **fixed (one chunk per slide, ~465 chars)** | 487 | 465 | **0.71 / 0.85** | **0.89 / 0.90** | **0.96 / 0.91** |
| structure | 655 | 345 | 0.64 / 0.73 | 0.85 / 0.85 | 0.85 / 0.85 |
| hierarchical | 655 | 345 | 0.64 / 0.73 | 0.85 / 0.85 | 0.85 / 0.85 |
| semantic | 1,396 | 199 | 0.61 / 0.65 | 0.83 / 0.79 | 0.86 / 0.79 |

Notes:
- `fixed` and `fixed+metadata` score identically: metadata adds filters, not embedding text, for PDFs.
- `structure` and `hierarchical` match exactly here. PDF slides have no heading markup, so both fall back to similar splits. Hierarchical's benefit (child chunk for search, parent for context) shows on documents with headings.
- Lesson: **a slide is already a natural chunk.** Splitting it further dilutes the meaning of each piece and lets several pieces of one slide crowd out other pages. Match chunking to the document's own units; semantic splitting also costs ~3× the index time.

### 5e. Metadata weight, MAS610 (40 questions, sources found)

Each chunk carries a hidden prefix (`Document: title · type · period`, `Section: heading`). A question that names a period or document type gets a bonus on chunks that agree and a penalty on chunks about another period.

| `RAG_W_METADATA` | MAS610 found | acme | biochem | fixtures |
| --- | --- | --- | --- | --- |
| 0.15 | 32/40 | - | - | - |
| 0.4 | 35/40 | - | - | - |
| **0.8 (default)** | **37/40** | 15/15 | 26/26 | 12/12 |

- A stronger weight helped and caused no regression on the other three sets, so 0.8 is the default.
- The 3 remaining misses are prose questions crowded out by about 27,000 narrated chunks (10,692 sample-XML values and 10,398 taxonomy rows). Open idea: cap narrated rows per file.
- Answers were not re-run at 0.8; only retrieval was.

### 5f. Narration for XML and XSD (fixtures, 12 questions)

| Reader | Sources found |
| --- | --- |
| XML read as plain text | 5/12 |
| One sentence per element, type, enumeration and sample value | **12/12** |

Lesson: structured data answers meaning questions only after it is turned into sentences. A reader change also invalidated the cached index, so the cache fingerprint now includes a reader version.

### 5g. Text-to-SQL on big data (acme, 151,200-row Parquet)

- The model sees only the question, the schema, 3 sample rows, the row count and a glossary file. It never sees the data, and at most 50 result rows come back.
- The guard allows one `SELECT` or `WITH`, rejects file functions and writes, and retries once with the database's own error.
- acme: 15/15 sources, 17/17 answers, including totals that must match the Excel workbook exactly (the generator asserts they do).
- Lesson: a glossary next to the file does the work metadata does for prose.

### 5h. Spark pipeline JSON (15 jobs, 14 questions)

Parsed into 7 tables (53 sources, 167 steps, 4,988 columns, 317 edges) and narrated per job and step (179 chunks, the only part embedded).

- Result: 13/13 sources found, 14/14 answers correct.
- The password question abstained correctly, because credentials are dropped at parse time.
- Cross-module question ("logic for `outstanding_amount` across all modules"): the SQL row gives the exact, complete list; the narration gives the readable context. Neither alone was as good.
- Bugs found only by running the app in a browser, not by tests: a SQL evidence row without an `evidence_id` crashed Generate answer, and hand-written YAML front matter broke 4 job documents (the suite scored 0/13 until `yaml.safe_dump`).

### 5i. Batching the embeddings did not help (Qwen3 0.6B on Apple GPU)

| Chunk size | One at a time | Batched (8, 16, 32, 64) |
|---|---|---|
| about 90 tokens | 17 ms | 15 ms |
| about 340 tokens | 37 ms | 52 to 72 ms |

The model does about 9,000 tokens a second either way, and the app adds no overhead of its own. The fix for slow builds is to embed fewer tokens: narrate only the typed-text columns of a big table, and send exact questions to SQL.

### 5j. Chunking strategies on four MAS610 PDFs (11 questions with known answers)

| Strategy | Chunks | Recall@3 | Precision@3 | Rank score | Index time |
|---|---|---|---|---|---|
| fixed | 659 | 0.73 | 0.24 | 0.73 | 24 s |
| structure | 1071 | 0.82 | 0.27 | 0.68 | 29 s |
| hierarchical | 1071 | 0.82 | 0.36 | 0.68 | 29 s |
| semantic | 2096 | 0.64 | 0.27 | 0.64 | 88 s |

One question is worth 0.09, so the structure gap is noise and `fixed` stays the default. Semantic is worse and about 3 times slower. Recall@k is the share of questions with an answer-bearing passage in the top k; precision@k is the share of the top k that contain it.

### 5k. Curated inputs and one linked project (chunking_demo, 4,000-incident trial)

- MAS610 as raw files (taxonomy, XSD, template) made about 27,000 passages and a build of about 20 minutes. Curated into one workbook plus three Parquet files it made 776 passages in under 10 seconds.
- `chunking_demo`: incidents (Excel), change requests (CSV), service levels (Parquet), a policy PDF, a review deck and a `glossary.md`. 18 questions: 15 answers correct, including a join from an incident to the change that caused it and counts over several files. Two policy questions lost to narrated ticket rows that share the word "ticket"; a per-file cap on the top results (no file more than half, table rows no more than two thirds) fixed the slides but not these two.

## 6. What to take away

1. Build the measurement first. Every claim above is a number you can re-run.
2. Change one variable at a time (scoring, reranker, encoder, chunking).
3. Defaults that "sound smarter" (reranker, bigger encoder, semantic chunking) lost here. Evidence beats intuition.
4. Small question sets are noisy: one question is ~4% on Biochem and ~6% on MAS610. Differences under ~0.05 are not conclusive.
5. Run the real app as well as the tests. Two bugs above passed 137 tests.
6. Citations and "review before generate" are what make answers checkable.

## 7. Caveats

- Questions were written by the same assistant that built the index, from slide titles. Some expected pages are debatable. A question set you write yourself is a better test.
- Only retrieval was measured, not answer quality (the judge and the Evaluation page cover that).
- Biochem and the first MAS610 runs used one document per dataset; acme and jsons are the cross-document tests.
- The sample pipeline files are small and invented. Real ones (70–90 pipelines of about 100 columns each, around 200 files) are untested.

## 8. Reproduce

From `or/work`, in the RAG environment:

```
python -m rag_core.suite_run data/acme data/questions/acme.json
python -m rag_core.suite_run data/jsons data/questions/jsons.json
python -m rag_core.suite_run data/mas610 data/questions/mas610.json --no-answer
RAG_W_METADATA=0.4 python -m rag_core.suite_run data/mas610 data/questions/mas610.json --no-answer
```

`--no-answer` measures retrieval only (fast, no model call). Each run writes a Markdown report. Question builders are in `data/questions/`.

## A judge can pass a wrong SQL answer

Question `mas610-67` (Loans and Advances dimensions and reports), local Qwen3 8B with an online judge. The model
searched `%Loans%` OR `%Advances%` and added `LIMIT 50`, silently dropping 15 of 65 rows. Two reports were missed,
two wrongly listed, and the judge scored 5/5 because it only sees the returned rows. Fixes: detect the cut-off and
cap the judge score in code, ask for grouped results, and define the term with an example query in the glossary.

## 9. Ideas to try next

- Write 20 of your own questions and re-run everything.
- Chunk size and overlap for `fixed` on a text-heavy document (not slides).
- Test `hierarchical` on a Markdown document with headings.
- Try a different reranker, or one fine-tuned on your domain.
- Add answer-quality scoring (judge model) to the comparison.
