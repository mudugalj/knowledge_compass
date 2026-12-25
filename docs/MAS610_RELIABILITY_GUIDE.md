# Making MAS610 answers reliable

What went wrong with the MAS610 questions, what was changed, how the two answer models compare, which chunking
each document needs, how to train the fine-tuned model next time, and how to repeat all of it.

Written 23 Dec 2026. All figures below come from runs on this machine (Apple M5 Pro, 48 GB) on that date.

---

## 1. Summary

The fundamentals are report taxonomy, cell specifications, data points and derivation logic. They are now answered
from the tables exactly, and the answer is checked against them.

| Test | Before | After |
| --- | --- | --- |
| Fundamentals, 23 questions, Qwen3 8B | 21 / 23 | **23 / 23** |
| Fundamentals, 23 questions, fine-tuned Qwen3 4B (`mas610-run2`) | looped until the token limit; 16 / 23 once decoding was fixed | **22 / 23** |
| MAS610 question file, right source retrieved (40 scored questions) | 32 / 40 | 35 / 40 |
| MAS610 question file, scored answers, Qwen3 8B | not measured | 14 / 14 |
| MAS610 question file, scored answers, fine-tuned 4B | not measured | 11 / 14 |
| Answers whose citations all link to retrieved evidence, Qwen3 8B | citations often garbled or written as "(passage 1)" | 54 of 62; 0 broken; the other 8 are refusals, the injection test and the empty query |
| "Which report has max cells?" on the raw `real_documents` dataset | answer listed H_1 = 368 | I_FX_IR_I, 2,140 |

The full "before" run was stopped partway to free the GPU, so the "before" answer scores for the full question
file were not measured. The fundamentals "before" figures were measured.

Most of the changes are general. They work for any regulation or dataset, because none of them reads a MAS610 name.
Only the glossary rule, the fundamentals question set and the adapter's visibility are MAS610-specific
(see section 4).

---

## 2. What was wrong

### 2.1 Where "368 cells" came from

The **MAS610** workspace pointed at a dataset called `real_documents`, built from the raw files in
`LLM_FineTuning/real_documents/mas610_artefacts`: `taxonomy.csv`, `report_overview.csv`, the 60-tab Excel
template, the XSD and a sample XML file. The curated folder `data/mas610` was not used.

- In that dataset every data file was both loaded into DuckDB **and** narrated as text, giving **25,080 embedded
  chunks**. The curated `data/mas610` has 781.
- For "Which report has max cells?" the SQL query was correct: `I_FX_IR_I, 2140`. Next to it, the evidence held
  narrated sample rows of `report_overview.csv`, where report H_1 shows 368.
- Qwen3 8B gave 2,140, then added a "comparison table" listing H_1 at 368. The sample and the exact result were
  competing, and a small model mixes them.

### 2.2 The fine-tuned model also wrote the SQL

The app used the answer model as the SQL writer. The fine-tuned adapter was never trained to write SQL. It joined
`report_overview` (several rows per report, one per form) to `taxonomy`, multiplying the counts: D2_I came out as
822 × 7 = **5,754 cells**.

### 2.3 The fine-tuned model looped

The app ran the adapter with thinking on and sampling. It was trained with thinking off, on one-line contexts and
one-sentence answers. It repeated one phrase ("16000 data points…") until it hit the token limit.

### 2.4 Weak citations

Each passage carried a long label, such as
`reference/mas610_reference.xlsx (rows)::sheet=report_overview;rows=6-7;passage=2`, and the prompt asked the model
to copy it exactly. 4B and 8B models shorten, merge or misspell these labels, so the app could not link them.

### 2.5 A field the model could not see

The exact cell lookup for "Which validation rules apply to B1 cell C9?" returned `rule_ids: BU_0003, BU_0183`.
Qwen3 8B still answered "not mentioned", because every field was packed onto one long semicolon-separated line.

### 2.6 "All B2 reports"

The SQL writer wrote `report = 'B2'`. No such report exists: the family is B2_1, B2_2_I, B2_2_II and so on. The
glossary did not say that a family name means a prefix.

### 2.7 Non-repeatable SQL

The SQL writer sampled at temperature 0.25, so the same question could produce different SQL on different runs.

---

## 3. What was changed

| # | Change | Files | Applies to |
| --- | --- | --- | --- |
| 1 | **Numbered sources.** The model sees `[S1]`, `[S2]` … and cites the number. The app swaps each number for the exact location, so the citation links in the UI work unchanged. A number that matches no passage is left as written, so it shows up unmatched. | `rag_core/generation/prompt.py`, `rag_core/evidence.py` | every dataset, every model |
| 2 | **An exact query replaces samples.** When a SQL query has read a whole table (and was not cut off at 50 rows), the narrated rows of that same file are removed from the evidence. The prompt also says a `SQL:` passage is exact: take every number and list from it. | `rag_core/collection.py`, `rag_core/bigdata/source.py`, `rag_core/generation/prompt.py` | every dataset |
| 3 | **Grounding check.** Every number of two or more digits and every code (report codes, cell addresses, rule IDs, element names) in an answer must appear in the evidence or the question. Any that do not are named in a warning under the answer: "Not found in the evidence: … The model may have changed these values." The evaluation records them too. | `rag_core/evidence.py`, `rag_evidence_app/results.py`, `rag_core/suite.py` | every dataset |
| 4 | **Readable cell lookups.** The exact cell lookup lists one field per line with a plain name, such as "Validation rules: BU_0003, BU_0183". | `rag_core/bigdata/cells.py` | any table with `report` and `cell` columns |
| 5 | **A dedicated SQL writer.** When the answer model is a subject adapter, Qwen3 8B writes the SQL. It sits in its own memory slot, so neither model reloads per question. | `rag_core/generation/local.py`, `rag_core/local_models.py` | every adapter |
| 6 | **Repeatable SQL.** SQL is written greedily (temperature 0), so the same question gives the same query. Tested: 3 runs, 1 distinct query each. | `rag_core/generation/local.py` | every dataset |
| 7 | **Adapter decoding.** The MLX adapter runs as it was trained: thinking off, greedy, repetition penalty 1.15 over the last 64 tokens, at most 768 new tokens. | `rag_core/generation/local.py` | MLX adapters |
| 8 | **Adapter registered and scoped.** `models.json` has the entry `disk:qwen3-4b-mas610-run2` with `"backend": "mlx"` and `"scopes": ["mas610"]`. The answer-model list shows it only when the dataset or workspace name contains "MAS610", ignoring case and punctuation. | `models.json`, `rag_core/catalog.py`, `rag_evidence_app/model_controls.py`, `rag_evidence_app/app.py` | config |
| 9 | **Glossary rules.** "B2 reports" means `report LIKE 'B2%'`. "Cells" are rows of `taxonomy`, "data points" come from `report_overview`, and formulas are in `template_formulas`. `validation_rules` is a count; listing a report's rules uses `taxonomy.rule_ids`. Two new example queries: the dimensions of one report, and the rule list of one report. | `data/mas610/reference/glossary.md`, `prep/mas610.py` | MAS610 data |
| 10 | **Fundamentals question set.** 23 questions with every expected answer read from the tables by SQL. | `data/questions/mas610_fundamentals.json` | MAS610 |
| 11 | **Scorer fix.** A SQL result now counts as coming from the files its query read, such as `taxonomy.parquet`. | `rag_core/suite.py` | evaluation |
| 12 | **Tests.** 8 new tests cover changes 1–5 and 8. The suite has 229 tests and all pass. | `tests/test_answer_reliability.py`, `tests/test_cell_lookup.py` | |

`mlx-lm 0.32.2` and `mlx 0.33.0` were installed into the project's Python environment (`.venv`). They are the versions the fine-tuning
environment uses.

---

## 4. General or MAS610-specific?

**General, for any dataset:** changes 1–7, 11 and 12. To reuse them for another regulation, nothing needs changing.

**Specific to MAS610:** the glossary rules (9), the question set (10) and the adapter's scope (8). For another
regulation, do the same three things:

1. Write a `glossary.md` next to the data files. Say what users' words mean in column terms: report families,
   "cells", "data points", and how the files join. The SQL writer reads it.
2. Write a fundamentals question set and take every expected fact from the tables with SQL, so a miss is always
   the system's fault, not the answer key's.
3. If you train an adapter for it, add `"scopes": ["<name>"]` to its `models.json` entry.

---

## 5. Results in detail

### 5.1 Fundamentals (`data/questions/mas610_fundamentals.json`, 23 questions)

| Group | Questions | Qwen3 8B | Fine-tuned 4B |
| --- | --- | --- | --- |
| Taxonomy counts (max, min, per report, per family, common type) | 7 | 7 | 7 |
| Data points, XML elements, validation rules, frequency | 4 | 4 | 4 |
| Cell specification (label, element, data type, rules, dimension) | 5 | 5 | 5 |
| Derivation logic (formula, inputs, dependent cells, most formulas) | 5 | 5 | 4 |
| Non-existent report or cell (must refuse) | 2 | 2 | 2 |
| **Total** | **23** | **23** | **22** |
| Average answer time | | 17.5 s | 1.5 s |

The adapter's miss is "Which cells depend on B1 cell C19?". It quoted C29's formula but did not name C29.

### 5.2 Full MAS610 question file (`data/questions/mas610.json`, 62 questions)

| | Qwen3 8B | Fine-tuned 4B |
| --- | --- | --- |
| Right source retrieved (40 scored) | 35 / 40 | 36 / 40 |
| Scored answers correct (14 with known facts or a required refusal) | **14 / 14** | 11 / 14 |
| Answers whose citations all link | 54 / 62, 0 broken | 46 / 62, 0 broken |
| Answers with a value not found in the evidence | 0 | 2 |
| Average answer time | 18.5 s | 1.6 s |

The two models ran before change 6 (greedy SQL), so their SQL differed slightly between runs. That is why the
source scores differ.

The fine-tuned model's 3 misses:
- **mas610-55** (MAS Notice 637, not in the corpus) and **mas610-60** (worst reporting bank, no data): it answered
  instead of refusing. It was never shown a refusal in training.
- **mas610-67** (Loans and Advances dimensions across reports): a long list the model shortened.

Retrieval misses that remain (both models):
- **mas610-09** (Banking Act, MAS powers to require information): the 219-page Act is cut into fixed windows.
  See 6.4.
- **mas610-20, 24** (A1 cover sheet, nil-submission flag): loosely phrased cell questions with no cell address,
  so the exact lookup cannot start.
- **mas610-26** (validation rules of B1) and **mas610-27** (dimensions of B2_1 cells): **fixed after this run.**
  For 26 the query returned the count (17), not the rule list. For 27 the SQL writer copied the glossary's Loans and
  Advances example, filter included, and got 0 rows. Two glossary examples (change 9) fixed both. See 5.4.

### 5.3 Which model to use

- **For a user-facing answer, use Qwen3 8B.** It got every fundamentals question right, refuses correctly and cites
  consistently.
- **The fine-tuned 4B is about 11 times faster** and now nearly as accurate on the fundamentals. It still fails to
  refuse questions outside the corpus, and it drops numbers from its sentences: "The report is I_FX_IR_I" without
  2,140. The query result table above the answer shows the number, and the grounding check catches changed values,
  but not omissions. Use it after the retraining in section 7.

### 5.4 Final check, after every change (Qwen3 8B)

| Set | Sources | Answers | Values flagged | Errors |
| --- | --- | --- | --- | --- |
| Fundamentals, 23 questions | 1 / 1 | **23 / 23** | 0 | 0 |
| The 16 table questions in `mas610.json` (10–16, 18, 26, 27, 41, 43, 52–54, 67) | 13 / 13 | 9 / 9 | 0 | 0 |

---

## 6. Chunking for each document

Every file is now on the default, `fixed+metadata`: 1,400-character windows overlapping by 250, with a hidden
prefix naming the document and section. That suits none of these documents well, because each has its own natural
unit. Fixed windows cut through those units.

| Document | Size and shape | Recommended | Why |
| --- | --- | --- | --- |
| MAS Notice 610 (2024) | 3 pages, 4,675 characters. Numbered paragraphs with (a), (b), (c) sub-items. | `structure+metadata` | A paragraph with its sub-items is one rule. Paragraph 5 lists the monthly (14 days), quarterly (30 days) and yearly (3 months) deadlines as (a), (b), (c). A fixed window can split them, and then a deadline question gets half the rule. The document is tiny, so this costs nothing. |
| Guidelines for Notice 610 and 1003 (18 Aug 2020) | 13 pages, 26,558 characters. Tables of No, Topic, Guidance, Appendix. | **Done: converted to Markdown** (`Guidelines_MAS610_1003_18_Aug_2020.md`), one section per guideline, then the annexes. Keep `fixed+metadata`: every section is under 1,400 characters, so each guideline is already one chunk. | Each row is one rule with its scope. A fixed window over the PDF separated the guidance from its topic and appendix, so mas610-38 ("valuation or classification") was missed. It passes since the conversion. |
| Frequently Asked Questions (3 Dec 2024) | 100 pages, 221,887 characters. Tables of numbered questions and answers under "Appendix X ‖ Annex Y ‖ Report …" headings. Answers can continue across a page. | **Done: converted to Markdown** (`FAQ_MAS610_1003_3_Dec_2024.md`), one section per question and answer, with its appendix and page in the section. Keep `fixed+metadata` for now: 284 of the 313 sections fit in one chunk, and the 29 longer ones split into two overlapping windows that both carry the heading. Try `structure` if long answers come back cut. | Users ask appendix-specific questions. A fixed window holds the end of one answer and the start of the next, and loses which appendix it is about. The PDF reader already finds these tables cleanly (serial number, question, response), so the conversion is reliable. |
| Banking Act 1970 | 219 pages, 433,216 characters. Sections and subsections; a "Singapore Statutes Online / Current version as at …" header on every page. | `hierarchical+metadata` (child is a subsection, parent is the section with its number and title). Strip the page header. Consider keeping only the Parts that matter to Notice 610. | It is about 63% of all the PDF text but rarely relevant to Notice 610, so it crowds out the others. The repeated header goes into every chunk's embedding. mas610-09 missed. |
| `mas610_reference.xlsx` (report_overview, xsd_types) | 82 report rows and the XSD type list | **Database + chunks** (as now) | Narrated rows answer meaning questions ("What is report B1?"). SQL answers counts and lists. Change 2 stops the narrated rows from contradicting an exact result. |
| `taxonomy.parquet` (11,292 cells), `template_formulas.parquet` (6,666 formulas), `xsd_enumerations.parquet` | Lookup tables | **Database only** (as now) | These questions need exact answers: SQL and the exact cell lookup handle them. Narrating them adds thousands of near-identical chunks. In `real_documents`, `taxonomy.csv` was narrated, and narrated rows are what produced the 368. |
| `glossary.md` | Notes for the SQL writer | Keep for the SQL writer, but stop embedding it (a future code change) | Its chunks are SQL examples. On table questions they took up to 3 of the 8 evidence slots. |
| Raw XSD, sample XML, 60-tab template (`real_documents`) | 2 MB each | Do not ingest raw. Run `prep/mas610.py`, which converts them into the files above. | The sample XML alone became about 10,000 narrated values that answer no specification question. |

The learning log (section 5j) measured all four strategies on these PDFs together: `structure` and `hierarchical`
reached recall@3 of 0.82 against 0.73 for `fixed`. With 11 questions that gap is one question, so measure again per
document.

### 6.1 The FAQ and Guidelines conversion

`prep/mas610_docs.py` turns both PDFs into Markdown. The app's Markdown reader makes one record per heading, so
each record is one natural unit.

**FAQ.** Each question becomes one section:

```
### Appendix B2 Annex-2 · Q3 (FAQ page 18)
**Appendix:** Appendix B2 || Annex-2 || Report B2 - Statement of Assets and Liabilities
**Question:** …
**Response:** …
```

Questions that continue onto the next page are joined. Every section names its appendix, so a question about one
report finds that report's answers. The "Version control" table at the end becomes its own section, and "What changed
in the Dec 2024 FAQ" now finds it first.

**Guidelines.** Guidelines 1 to 58 each become one section (`### Guideline 7. …`) with their category and the notice
they apply to. The worked examples inside guidelines become Markdown tables. After them come the annexes: the
fiduciary example, the SSIC industry mapping (one section per industry, with its SSIC codes and "of which" lines)
and the illustrations, each with its tables.

**Nothing is lost.** The script compares the words in the PDF with the words in the Markdown, leaving out page
numbers and repeated column headers. It stops with an error if more than 0.2% are missing. The last run was:

| File | Sections | Source words not found |
| --- | --- | --- |
| `FAQ_MAS610_1003_3_Dec_2024.md` | 312 questions + version control | 0.00% |
| `Guidelines_MAS610_1003_18_Aug_2020.md` | 58 guidelines + annexes (81 sections) | 0.08% (`in`, `s`, `n`, from repeated copies of example tables in the PDF text) |

**Result.** Retrieval went from 36/40 to 37/40 (mas610-38 now passes); the dataset is 974 chunks. Two questions in the
file have no real answer in these documents: the Guidelines mention consolidated reporting only once (an SME line),
and the FAQ never mentions nil returns (mas610-34, mas610-35). The model should say it cannot find them.

**Not done yet:** stripping the Banking Act header and stopping `glossary.md` from being embedded. They are the next
steps for the remaining misses (mas610-09 is the Banking Act; mas610-24 and mas610-29 are loosely worded cell
questions).

---

## 7. Fine-tuning: what the current adapter learned, and how to train the next one

### 7.1 The `mas610-run2` training run

| Setting | Value |
| --- | --- |
| Base model | `models/Qwen3-4B-4bit` (MLX) |
| Method | LoRA, rank 8, scale 20, dropout 0, last 8 layers |
| Learning rate | 5e-6, constant, Adam |
| Steps | 925 at batch size 1 (one pass over the data) |
| Max sequence length | 1,024 tokens |
| Prompt masking | on |
| Started from | `adapters/mas610-expanded-v1` |
| Data | 925 train / 58 valid / 52 test |
| Final loss | train 0.000, validation 0.004 |

### 7.2 What the data taught it

- About 90% of the 925 examples come from five question templates: data type of an element, XML path of an
  element, which report contains an element, and two deadline templates.
- The median context is 207 characters, one line, and the median answer is 59 characters, one sentence.
- No example cites a source. None refuses. None has more than one passage. Two contain a SQL result.
- A loss of 0.000 means it memorised the pattern "copy one field from a one-line context".

In the app, the model gets eight mixed passages, a SQL table and a request for cited Markdown. It had never seen
that, which is why it looped, dropped numbers and did not refuse.

**Facts belong in the tables, not in the weights.** The taxonomy changes with each MAS release, and SQL already
answers it exactly. Train the adapter on **behaviour**: reading the app's evidence format, copying values exactly,
citing, and refusing.

### 7.3 Recommended next run

**Data, 2,000 to 5,000 examples, built from the app's own prompt.** Use `SYSTEM` and `prompt()` from
`rag_core/generation/prompt.py` with numbered evidence `[S1]` … `[S8]`, so training matches what the app sends.

| Share | Kind | The target answer |
| --- | --- | --- |
| 30% | A SQL result (count, top-N, list, family total) among other passages | States every number or list exactly as in the result, cites `[Sn]`, and does not recount. |
| 20% | An exact cell lookup (fields, formula, input cells, dependent cells) | Names the asked fields, formula and dependants exactly, and cites. |
| 20% | Prose from the Notice, FAQ and Guidelines | Answers in one or two sentences and cites the page passage. |
| 15% | Several passages with distractors (another report, sample rows) | Uses only the passage that answers the question. |
| 15% | Refusals: the answer is not in the evidence, a report or cell does not exist, the question is off topic | Says what is missing and invents nothing. |

- Cap any one question template at 10% of the data.
- Split train, validation and test **by report**, not at random. The test then shows whether it generalises to
  reports it has not seen.

**Settings for MLX LoRA on Qwen3-4B-4bit:**

| Setting | Recommended | Why |
| --- | --- | --- |
| Start from | the base model, not `mas610-expanded-v1` | The earlier adapter carries the one-line template habit. |
| `max_seq_length` | 4,096 | Eight passages plus a SQL table take about 2,000 to 3,000 tokens. At 1,024 the prompts are cut off. |
| `num_layers` | 16 | Reading long, mixed evidence needs more than the last 8 layers. |
| LoRA rank / scale / dropout | 16 / 20 / 0.05 | More capacity for a broader task; a little dropout against memorising. |
| Learning rate | 1e-5, cosine decay, 50 warm-up steps | |
| Batch | 1 with `grad_accumulation_steps` 4 (effective 4) | Steadier updates at the same memory. |
| Epochs | 2, keeping the checkpoint with the lowest validation loss | |
| `grad_checkpoint` | on | Fits 4,096-token sequences in memory. |
| `mask_prompt` | on | Learn the answer, not the evidence. |
| `steps_per_eval` / `save_every` | 100 / 200 | Catches the best checkpoint. |
| Chat template | `enable_thinking=False` | Matches how the app runs it. |

**Accept the adapter only if,** in this app:

- it matches Qwen3 8B on `mas610_fundamentals.json`, at 23/23
- it refuses mas610-55 to 60
- the grounding check flags no answers

---

## 8. Step-by-step guide

Run every command from the project folder (`~/Documents/knowledge_compass`), with the environment active:

```bash
cd ~/Documents/knowledge_compass
source .venv/bin/activate
```

### Step 1. Install the MLX runtime (once)

```bash
pip install "mlx-lm==0.32.2" "mlx==0.33.0"
```

### Step 2. Prepare the curated inputs

The raw files are an XSD, the Excel template, `report_overview.csv` and `taxonomy.csv`. Put them in one folder and
convert them:

```bash
python -m prep.mas610 --raw <folder with the raw files> --out data/mas610/reference
```

This writes `mas610_reference.xlsx`, `taxonomy.parquet`, `template_formulas.parquet`, `xsd_enumerations.parquet`
and `glossary.md`. It includes the report-family rule from section 3.

Put the FAQ and Guidelines PDFs in `data/mas610_raw/notices/`, **outside** the dataset folder, and convert them:

```bash
python -m prep.mas610_docs --pdfs data/mas610_raw/notices --out data/mas610/notices_announcements
```

It prints each file's section count and the share of source words not found, and stops if that share is over 0.2%
(section 6.1). The PDFs must not stay in the dataset folder, or each passage is indexed twice. Put the other two
PDFs, MAS Notice 610 and the Banking Act, in `data/mas610/notices_announcements/` as they are.

Use this folder for questions, **not** the raw `real_documents` folder (see 2.1).

### Step 3. Build the dataset

```bash
python -m rag_core.suite_run data/mas610 data/questions/mas610.json --no-answer
```

This builds the dataset `mas610` (about 974 chunks) and scores retrieval. The build reuses unchanged files, so a
rebuild after editing one file is quick. After any change to a file in the folder, build again. The app refuses
to answer from a changed source until you do.

In the app, the same is **Sources → paste `data/mas610` → Build all**.

### Step 4. Point the MAS610 workspace at the curated dataset

Open **Datasets & models** in the app and set the **MAS610** workspace to the dataset `mas610`. It currently holds
only `mas610` (done on 24 Dec 2026). Before that it held `real_documents`, the raw files (25,080 chunks), which
gave the 368 answer.

### Step 5. Choose chunking for each PDF

On **Sources**, set each PDF's chunking as in section 6: Notice → `structure`, Banking Act → `hierarchical`.
Leave metadata on. Build again. To compare strategies on your own questions:

```bash
python -m rag_core.chunk_compare data/mas610/notices_announcements data/questions/chunking_mas610.json
```

### Step 6. Register an adapter (only for a new one)

Add an entry under `"disk"` in `models.json`:

```json
"disk:qwen3-4b-mas610-run3": {
  "roles": ["answer"], "name": "Qwen3 4B · MAS610 fine-tune (run3)", "images": false,
  "backend": "mlx", "scopes": ["mas610"],
  "filename": "/Users/jayaprakash/Documents/ChatGPT/LLM_FineTuning/models/Qwen3-4B-4bit",
  "adapter": "/Users/jayaprakash/Documents/ChatGPT/LLM_FineTuning/adapters/mas610-run3",
  "description": "LoRA fine-tune of Qwen3 4B (MLX) · text and table results"
}
```

`filename` is the base model folder, and `adapter` the folder holding `adapters.safetensors` and
`adapter_config.json`. Restart the app. The model appears only for datasets and workspaces whose name contains
MAS610. Qwen3 8B writes its SQL automatically.

### Step 7. Run the tests

```bash
python -m unittest discover -s tests
```

All 229 should pass.

### Step 8. Evaluate both models

```bash
mkdir -p reports
for m in disk:qwen3-8b disk:qwen3-4b-mas610-run2; do
  RAG_DISK_ANSWER_MODEL=$m python -m rag_core.suite_run data/mas610 data/questions/mas610_fundamentals.json \
      --limit 8 --report reports/fundamentals_${m#disk:}.md
  RAG_DISK_ANSWER_MODEL=$m python -m rag_core.suite_run data/mas610 data/questions/mas610.json \
      --limit 8 --report reports/mas610_${m#disk:}.md
done
```

`--limit 8` matches the Ask page, which uses 8 passages for this dataset. Expect about 7 minutes for the 8B on the
fundamentals and 20 minutes on the full file. The 4B takes about a minute each.

### Step 9. Read the results

- `source` **pass** means the expected file was among the evidence. `answer` **pass** means every expected fact
  appears in the answer, or that it refused when it should.
- **FAIL on a fundamentals question** is always a system error, because the facts come from the tables. Open the
  report row and check, in order: did SQL or the cell lookup run, was its SQL right, did the answer copy it?
- In the app, a yellow **"Not found in the evidence: …"** warning names values the model changed. Treat that answer
  as unverified.

### Step 10. Do the same for another regulation

Prepare curated tables (step 2), and write a `glossary.md` and a fundamentals question set as in section 4. Build,
test and evaluate with steps 3, 7 and 8.

---

## 9. Next steps, in order

1. ~~Point the MAS610 workspace at `mas610`~~ (done, step 4).
2. ~~Convert the FAQ and Guidelines to Markdown~~ (done, section 6.1).
3. Use `hierarchical` for the Banking Act and strip its page header.
4. Stop embedding `glossary.md`; keep it for the SQL writer.
5. Retrain the adapter as in section 7, and accept it only against the bar in 7.3.
6. Rerun the full `mas610.json` on both models (step 8) to record the final scores for the whole file. Only the
   table questions were rerun after the last glossary change.
