# User guide: from a folder of files to answers you can check

Written for: people who will use Knowledge Compass on their own project folder.

Follow the steps in order the first time. Each one says what you will see and what to do if it does not look right.

## 0. Start the app

```bash
source ../.venv-rag/bin/activate
python run_local.py          # opens http://127.0.0.1:8501
```

With the default offline models everything runs on your machine and nothing is sent anywhere.

To use an online model, add these to `.env` (never commit that file):

```
ANTHROPIC_API_KEY=...
RAG_ALLOW_HOSTED_ANSWER=1     # answer online
RAG_ALLOW_HOSTED_JUDGE=1      # judge online
```

## 1. Prepare one folder per project

Put every artefact of the project in **one folder**. Files in the same folder are built together and can be linked in questions.

| Bring | Notes |
| --- | --- |
| PDF (also with images), PowerPoint, Markdown | Read for meaning |
| Excel (many tabs allowed), CSV | Loaded into a database for counts and filters; typed text is also searchable |
| Parquet | Database only, any size |

Convert anything else **before** you bring it: XML, XSD, JSON, database tables and code become CSV, Excel or Parquet. `prep/mas610.py` is a worked example.

Optional files that make answers better:

- `glossary.md` in the folder. Say what each file is, which columns are keys, and how files join. Example: `data/chunking_demo/glossary.md`. Use `<file>.glossary.md` for one file only.
- `<file>.narrate.txt`. For a big table, list the columns that hold typed text (one per line). Without it the app guesses.
- A question file with known answers (see step 8). Copy the shape of `data/questions/chunking_demo.json`.

One PDF on its own works too. You do not need the optional files.

A **dataset** is one folder built together. A **workspace** groups datasets so one question searches all of them.

## 2. Scan the folder (Sources page)

1. Open **Sources**. Paste the folder path.
2. Press **Scan and choose**. Nothing is built yet. You get a table with one row per file and what the app plans for it.
   Press **Build all** instead if you want the defaults with no choices; then go to step 7.

## 3. Choose what happens to each table

In **Tables: database, chunks or both?** each data file has a *Use* choice:

- **Database + chunks** (default for files under 100,000 rows): exact answers from SQL, and meaning questions over narrated rows.
- **Database only**: counts, filters and joins. Pick this for numbers, ids and codes.
- **Chunks only**: searched by meaning. Pick this for a table converted from JSON that reads like text.

If a choice means a long embedding run, a note shows the estimate (about 3 minutes for 30,000 rows). *Database only* skips it.

## 4. Choose chunking for each document

In the files table, use the **Chunking** column for PDFs, slides and Markdown. `fixed` is the default and is right unless a comparison shows otherwise.

To compare first:

1. Tick the documents.
2. Open **Compare chunking strategies before you embed**.
3. Pick strategies, give a questions file, press **Compare on ticked documents**.
4. Read the recommendation. Press the button under the table to apply it, or ignore it.

Recall@3 is the share of questions whose answer is in the top 3 passages. Differences under about 0.1 on a small question set are noise.

## 5. Review the metadata tags

Open **Review metadata tags used for filtering** with documents ticked. You see the proposed title, type (policy, report, notice, ...) and period (2025Q2). Leave a row to accept it. Change a cell and press **Save tag changes** to correct it. A correction means that file is embedded again with the new tags.

## 6. Load and embed

1. Tick the data files and press **Load N into database**.
2. Tick the documents (and the `(rows)` narrated copies) and press **Embed N documents**.
3. Watch the live table: format, destination, chunking, progress, passages.

Cancel with the Stop button at the top right if needed. A stopped build keeps what was finished.

## Group datasets into a workspace

**More → Datasets & models → Workspaces**: name it, choose datasets, **Save workspace**, then pick **Workspace · name** on **Ask**. Indexes are reused. Datasets must share one embedding model. Documents are ranked together; table queries run per dataset (up to three best matches), so keep files that must be joined in one dataset.

Flatten nested files (XSD, XML, JSON) into tables first, one row per element, value or step with readable names: answers are easier to read and cite, and counting and impact questions work.

## Ask for the logic of a cell

Name the report and cell (`cell C29 in report B1` or `B1!C29`). The app reads the label, formula, input cells and dependents from every table that has `report` and `cell` columns, without a model writing the query.

**Your organisation's logic:** make a CSV or Excel table with `report`, `cell` and your own columns (internal field, source system, rule, owner; `formula` is traced). Put it in its own dataset, load it as Database and add that dataset to the workspace.

## Connections and agents

**Show connections** on Ask draws the workspace's datasets, documents, tables, tags and agent tools, linked by membership, shared columns, document type and appendix references. It is laid out in layers (agents, workspace, datasets, shared topics); click an item to see its links.

An **agent** (`data/agents/*.json`: name, targets, tools, description, instructions) is locked to the listed workspaces or datasets. There is no agent to select: the question decides which agents take part, and **Agents involved** names them. **Ask** plans up to four tool calls (`cell_logic`, `query_data`, `impact`, `search_documents`), shows them under **Agent steps** and answers. With an online model, evidence is sent without a review step.

## Agents working together

**More → Agents** creates and edits agents (stored in `data/agents/`). Each has a role, the workspaces it is attached to, tools, keywords and routing instructions. A workspace has one **primary** agent; **assistants** are invoked when a question has one of their keywords, and a two-part question is split between them.

## Tools on the Agents page

Only tools with data to work on are offered: documents enable searching and specifications, tables enable queries and impact, and cell or lineage data enables cell logic or tracing.

## Models and retrieval

Pick the answer model and judge inside the question box. Set **Results to retrieve per question** for a workspace or dataset under **More → Datasets & models** (2 to 12).

## Write a specification

Ask for one in a workspace that has the spec writer agent, for example *write the spec for loans and advances logic*. It gives key facts (cells, reports, country scope, dimensions), cited rules, line items, formulas and, where lineage exists, business logic with the tables and columns behind it. Only a specification has a **Download Markdown** button; other questions are ordinary Q&A. The narrative is written by a model: read the **Gaps and points to verify** section.

To widen or narrow it, open **More → Agents → Spec writer agent**: choose the parts, add written sections (`heading | searches | what to write`), set list limits and business words, and give writing guidance in the instructions.

Qwen always reasons before answering; there is no thinking selector. If reasoning runs past its limit, it answers directly.

## Trace a cell through its SQL

```bash
python -m prep.lineage cells.json --name my-lineage --workspace MAS610   # load into the workspace
python -m prep.lineage --remove my-lineage                               # remove it completely
```

Each cell in the JSON has a `cell_id`, its attributes and `L4_SQL` to `L0_SQL`, written to `data/lineage/` (ignored by git). Ask, for example, *trace the SQL for loans and advances in EUR col14*. The lineage assistant shows a written explanation, the flow and each level's SQL. A model on this machine writes the explanation from the parsed SQL, even when an online answer model is chosen, unless the agent's `allow_online` is true. Other tools never read these tables. Level order and product words are in `data/agents/lineage.json`.

## 7. Ask (Ask page)

1. Choose a workspace or a dataset.
2. Choose the **Answer model** and, if you want a second opinion, the **Judge model**. *Online* models send your question and the kept evidence to Anthropic. If a choice cannot be used, a warning says why and **Find evidence** stays disabled.
3. Type a question. Press **Find evidence**. You see the passages and, for data questions, the SQL and its result table.
4. Untick any evidence you distrust. For an online model, tick the approval box. Press **Generate answer**.
5. Every claim carries a citation. Click it to open the file, page or slide, and section in a side panel. The full list is in the **Sources** box under the answer.
6. With a judge, **Judge evaluation** appears under the answer: a verdict and one card each for accuracy, grounding and citation support.

Changing a model clears the current evidence; press **Find evidence** again.

Ask exact questions in exact terms ("How many P1 incidents were opened in 2025?"). Ask meaning questions in plain words ("What did we do when the connection pool ran out?"). Name an id or a period when you have one: the app uses it.

### Questions by role (MAS610 example)

| Role | Example | Answered from |
| --- | --- | --- |
| Regulatory user | By when must quarterly forms be submitted? | The Notice |
| Business analyst | How is TOTAL ASSETS calculated in B1? | `template_formulas` |
| Technical, impact analysis | If Bk_Residency changes, which reports and cells are affected? | `taxonomy` |
| Project manager | Which annexes sit under Appendix B2? | `report_overview` |
| Workload planning | How many forms does a foreign bank file each quarter? | `report_overview` |

Run the whole set with `python -m rag_core.suite_run data/mas610 data/questions/mas610_personas.json`.

## 8. Check quality (Evaluation page)

- **Latest answer**: review the last answer claim by claim against its evidence.
- **Reference questions**: keep a checklist of expected facts per dataset.
- **Question file**: pick a dataset, give a JSON file of questions with expected facts or sources, press **Run questions**. Retrieval-only is fast. Switch on answers to check the facts in each answer (slow).

From a terminal: `python -m rag_core.suite_run <folder> <questions.json> [--no-answer]`.

## 9. Keep it healthy (More, then Datasets & models)

- Choose the embedding model for new indexes. Answer and judge models are on **Ask**.
- **Index maintenance**: pick a dataset to see which files are ready or need work, refresh changed files, rewrite indexes, clear or restore filter metadata.
- **Delete a dataset** shows exactly what goes before it does.

## When something looks wrong

| You see | Try |
| --- | --- |
| A file is skipped | It is not one of the allowed formats. Convert it first. |
| Counts are wrong or empty | Use *Database + chunks* or *Database only* for that table, and describe the columns in `glossary.md`. |
| A policy or slide never appears | Its wording may be crowded out by table rows. Name the document or the period in the question. |
| "A query result was cut off" | Only 50 rows fit. Ask for one row per report or item, or narrow the question. |
| A business term is matched wrongly | Write how your data spells it, with an example query, in `glossary.md`. It applies from the next question. |
| The answer ignores a file | Check the file is in the dataset (Datasets & models), and that its status is ready. |
| Build is slow | Large tables take minutes to embed. Use *Database only* or `<file>.narrate.txt`. |
| Page shows an old error after you changed code | Restart `python run_local.py`. |
