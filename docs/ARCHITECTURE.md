# How it works

```mermaid
flowchart LR
  F[Your files] --> R[readers] --> C[chunking] --> E[index: embed and save]
  F --> T[tables: DuckDB]
  Q[Question] --> S[retrieval]
  E --> S
  Q --> W[model writes SQL] --> T
  S --> V[evidence, up to 12 items]
  T --> V
  V --> A[answer with citations] --> K[checks and optional judge]
```

**The rule:** if text means something, embed it; if you filter or total it, keep it as a table and ask in SQL.
Smaller tables get both.

## The engine, file by file

| File in `rag/` | Job |
| --- | --- |
| `readers.py` | A file becomes pages of text with a location. Add a format here |
| `metadata.py` | Title, document type and period of each document |
| `chunking.py` | Pages become passages: `fixed`, `structure`, `hierarchical` or `semantic` |
| `index.py` | Embeds the passages of one file, saves them, searches them. Reuses what did not change |
| `retrieval.py` | Scores passages: meaning, words (BM25), codes, metadata. All settings are here |
| `tables.py` | Files as SQL tables. One read-only `SELECT`, no file access, one retry |
| `collection.py` | A whole project: searches everything and picks the evidence |
| `answer.py` | Fits the evidence, maps citations, flags numbers that are not in the evidence |
| `models.py`, `models.json` | Local models, your model server, or Claude |
| `judge.py` | A second opinion on an answer, on request |
| `ingest.py` | Folder to project: scan and build |
| `datasets.py` | Saved projects and groups of projects |
| `evaluate.py` | Scores a project on questions with known answers |
| `profiles.json` | Optional search settings and synonyms per project |
| `config.py`, `tracing.py`, `check.py` | Settings; the recorded steps; the installation test |

## The API

| Endpoint | Job |
| --- | --- |
| `GET /api/projects`, `DELETE /api/projects/<name>`, `POST /api/workspaces` | List, delete, group |
| `GET /api/folders`, `POST /api/scan` | Choose a folder, see what each file would become |
| `POST /api/build`, `GET /api/build` | Start a build, follow its progress |
| `POST /api/runs`, `GET /api/runs`, `GET /api/runs/<id>` | Ask, list, open |
| `GET /api/runs/<id>/events` | Live steps, as server-sent events |
| `POST /api/runs/<id>/approve` | Continue with the evidence you ticked |
| `GET /api/models`, `/api/settings/retrieval`, `/api/docs`, `/api/health` | What the app offers |

Ask from a script:

```bash
curl -s http://127.0.0.1:8010/api/runs -H 'Content-Type: application/json' \
  -d '{"scope": "handbook", "question": "What is the hotel limit?", "approve": "auto"}'
# returns {"id": "..."}; then: curl -s http://127.0.0.1:8010/api/runs/<id>
```

## Safety

- Your files are only read. SQL runs in a locked-down in-memory database that sees only the project's tables.
- Every citation is a real location. Numbers and codes that are not in the evidence are flagged.
- An answer is refused if a source changed after it was retrieved.
- Nothing goes online unless you allow Claude in `.env`. A model server gets the question and the evidence, so use your own.

## Working on it

`cd web && npm run dev` serves the web app with live reload on port 5173 and uses the API on 8010.
Tests: `python -m unittest discover tests`.
