# Data

One folder per project. Put your files in `data/<your project>/`, in any sub-folders you like, then build it on the
**Data** page or with `python -m rag.ingest data/<your project>`.

- Nothing you add here is committed: git ignores everything except the sample. A folder anywhere else on your disk works too.
- Your files are read, never changed. The indexes go to `.rag/`.

| Files | What happens |
| --- | --- |
| PDF, Word (`.docx`), PowerPoint (`.pptx`), Markdown | Split into passages and searched by meaning |
| CSV, TSV, Excel | Both: a table asked in SQL, and rows searched as text. Above 100,000 rows: SQL only |
| Parquet | A table asked in SQL |
| JSON | A table when it is a list of records, and searched as text |
| Any other text: `.txt`, code, XML, HTML, logs | Split into passages |
| Images, archives, old `.doc`/`.xls`/`.ppt` | Left out, and the scan says so. A scanned PDF needs OCR first |

Two optional helpers, placed next to a table:

- `glossary.md` (or `<file>.glossary.md`): what the columns and codes mean. The model reads it before writing SQL. This is
  the cheapest way to better answers.
- `<file>.narrate.txt`: for a table above 2,000 rows, the columns to search as text, one per line.

## What is here

- `mas610/`: the sample. Public MAS Notice 610 documents, a glossary, and reference tables.
- `questions/`: questions with known answers for the sample, used by `python -m rag.evaluate`.
