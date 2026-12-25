# Getting started: from an empty machine to answers, workspaces and a fine-tuned model

Written for: anyone setting up Knowledge Compass for the first time, on a laptop or a test server in the
organisation. Follow the sections in order. Each step says what to run, what you should see, and where to read
more.

---

## The two apps (kept separate)

| App | For | Start | Where |
| --- | --- | --- | --- |
| **Streamlit workbench** | **Every workspace.** This is where the project started. Build datasets, create embeddings, group workspaces, ask, evaluate | `python run_local.py` → http://127.0.0.1:8501 | `rag_evidence_app/` |
| **MAS610 chat** (React + FastAPI) | The **MAS610 workspace only**: chat with follow-ups, routing to assistants, judge, trace | `python -m server` → http://127.0.0.1:8010 | `web/`, `server/` |

Both use the same engine (`rag_core/`), the same datasets and the same workspaces. Anything you build in Streamlit
is available to the MAS610 chat, and the chat never changes how Streamlit works. Datasets, embeddings and
workspaces are always managed in Streamlit (or from the command line), never in the chat.

---

## 1. Install

```bash
cd knowledge_compass
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements/local.txt -r requirements/server.txt
```

Put the model files in `.models/` (git ignores the folder):

| File | Role |
| --- | --- |
| `.models/Qwen3-Embedding-0.6B.gguf` | Embedding model: turns text into vectors |
| `.models/Qwen3-8B.gguf` | Answer model, SQL writer and judge |

Optional:

- **Node 20 or later**, only to build the chat once (`cd web && npm install && npm run build`).
- **For fine-tuning on Apple Silicon:** `pip install "mlx-lm==0.32.2" "mlx==0.33.0"`.

**Check:** run `python -m unittest discover -s tests`. It should end with `OK`.

---

## 2. Where to keep source files

**Rule: one folder per project, under `data/`.** Files in the same folder are built together and can be joined in
one question.

```
data/
  <project>_raw/        what you received, untouched (XML, XSD, JSON, PDFs as delivered)
  <project>/            curated inputs the app reads: PDF, PowerPoint, Markdown, Excel, CSV, Parquet
    glossary.md         optional: what each file is, which columns are keys, how files join
    <file>.glossary.md  optional: meaning of one table's columns
  questions/<project>.json   optional: questions with known answers, to measure quality
.rag/                   generated: indexes, saved datasets, tables, runs. Safe to delete; rebuilds from data/
.models/                model files
```

**What the app reads.** PDF, PowerPoint, Markdown, Excel (many tabs), CSV and Parquet. Convert everything else
first:

- XML, XSD and JSON become tables (Parquet or CSV) or Markdown, one row per element, value or step.
- Database tables become Parquet extracts.
- `prep/mas610.py` and `prep/mas610_docs.py` are worked examples.

**The rule of thumb:**

- If the data **means something** (prose, definitions, rules), it is chunked and embedded.
- If you need to **filter or total** it (cells, transactions), it stays a table and is queried with SQL.

**The MAS610 example as it is laid out today:**

| Path | What |
| --- | --- |
| `data/mas610_raw/` | Raw MAS files: XSD, form template, CSVs, original FAQ and Guidelines PDFs |
| `data/mas610/notices_announcements/` | Notice PDF, Banking Act PDF, FAQ and Guidelines as Markdown (one section per question) |
| `data/mas610/reference/` | `taxonomy.parquet` (11,292 cells), `report_overview`, `template_formulas`, `xsd_enumerations`, `mas610_reference.xlsx`, `glossary.md` |
| `data/mas610_kl/` | Knowledge layer: rules, metrics, synthetic records |
| `data/mas610_lineage/` | Sample lineage per return (L4–L0 queries, cell_id → XML cell) |
| `data/lineage/<name>/` | Loaded lineage assets. **Git ignores this folder,** so real queries are never committed |

**Restricting where sources may come from.** In a shared environment, set `RAG_SOURCE_ROOTS` to the allowed
folders. The app then refuses any source outside them.

**Never put generated files in the project root.** Indexes go to `.rag/`, or to `$RAG_INDEX_DIR` when it is set.

---

## 3. Create the embeddings (build a dataset)

Embedding turns each passage into a vector, so a question can find passages with the same meaning. A **dataset**
is one built folder: its passages, embeddings and tables.

### In Streamlit

1. Open **Sources** (http://127.0.0.1:8501). Paste the folder path, for example `data/mas610`, then press **Scan
   and choose**.
2. For each **table**, choose *Database + chunks*, *Database only* or *Chunks only*. The size rule sets a default.
3. For each **document**, choose a chunking strategy. Use **Compare** when unsure. Then accept or correct the
   metadata tags (title, type, period).
4. Press **Load N into database** for the tables, then **Embed N documents**. A live table shows each file's
   progress.

Or press **Build all** to use the defaults for everything.

### From the command line

```bash
python -m rag_core.suite_run data/mas610 data/questions/mas610.json --no-answer
```

This builds the dataset `mas610` (about 974 passages). It reuses files that have not changed, then scores retrieval
on the question file, which needs no answer model.

### Good to know

- **Rebuild after you change a file.** The app refuses to answer from a changed source until you do. A rebuild only
  re-embeds the files that changed.
- **Time:** documents take seconds to minutes. Narrating big tables takes longer: about 3 minutes for 30,000 rows.
  The app warns before a long run.
- **Index status, refresh and deletion** are under **More → Datasets & models**.
- **One embedding model per workspace.** Datasets grouped together must use the same embedding model.

---

## 4. Use workspaces

A **workspace** groups datasets so one question searches them all. Indexes are reused, so nothing is rebuilt.

### Create or change a workspace

1. In Streamlit, open **More → Datasets & models → Workspaces**.
2. Name the workspace and choose its datasets.
3. Press **Save workspace**.

### Add a lineage file to a workspace (command line)

```bash
python -m prep.lineage data/mas610_lineage/returns/B2_2_I.json --name mas610-lineage-sample --workspace MAS610
python -m prep.lineage --remove mas610-lineage-sample        # take it out again
```

### Ask in a workspace

- **Streamlit:** on **Ask**, pick **Workspace · name**. This works for every workspace.
- **MAS610 chat:** it always uses the **MAS610** workspace, which today holds `mas610` and
  `mas610-lineage-sample`.

### What follows the workspace name

| Setting | File | MAS610 today |
| --- | --- | --- |
| Retrieval profile | `retrieval_profiles.json` (matched by name, ignoring case) | BM25 off, rarity weighting and synonyms on |
| Agents | `data/agents/*.json` (`"targets"`) | Lead agent, Cell Explainer, Cell lineage agent, Spec writer |
| Fine-tuned models | `models.json` (`"scopes"`) | Shown only where the name contains MAS610 |

### How documents and tables are searched

- Documents from all datasets are ranked together.
- Table queries run per dataset. So keep tables that must be **joined** in the **same** dataset folder.

**Check:** run `curl -s http://127.0.0.1:8010/api/workspaces`, or look at the workspace list in Streamlit.

---

## 5. Train a fine-tuned model from the base model: detailed steps

Do this only to teach the model **how to answer** (short, cited, numbers copied, refuses when evidence is missing).
Facts come from tables and the knowledge layer, never from training. The full guide, with the reasons for each
setting, is [MAS610_FINETUNE_GUIDE.md](MAS610_FINETUNE_GUIDE.md).

**Requires:** an Apple Silicon Mac (MLX), the MAS610 dataset built (section 3), and the knowledge layer in
`data/mas610_kl/`.

### Step 1. Get the base model (once)

```bash
python -m mlx_lm convert --hf-path Qwen/Qwen3-4B -q --mlx-path <models>/Qwen3-4B-4bit
```

This downloads Qwen3 4B from Hugging Face and writes a 4-bit MLX copy, about 2.3 GB.

### Step 2. Choose a run name and your folders

Nothing needs editing: set these in the terminal you train from.

```bash
export FT_RUN=run4                          # a new name for every run
export FT_BASE=<models>/Qwen3-4B-4bit       # the base model folder from step 1
export FT_ADAPTERS=<adapters>               # adapters go to <adapters>/mas610-run4
python -m finetune.settings                 # shows the folders the run will use
```

To add your own question-and-answer examples, put them in `finetune/my_examples/` (format and rules: fine-tuning
guide section 11, sample in `finetune/my_examples_sample.jsonl`).

### Step 3. Build the training data (about 2 minutes)

```bash
python -m finetune.build_data
python -m unittest tests.test_finetune_data
```

**Output:** `finetune/data/run4/train.jsonl`, `valid.jsonl` and `test.jsonl`. Run3 had 2,542, 199 and 377
examples; your own examples are added to those. Any of yours that fail a check are listed with file, line and
reason: fix them and build again.

**Read before training** (in `finetune/reports/run4/`):

- `leakage.md`. No evaluation question, cell or fact may be in the training data.
- `data_stats.md`. The families should be balanced, with some refusals.

### Step 4. Check the training settings

Keep run3's settings unless you are testing a change:

- LoRA on 16 layers, rank 16, dropout 0.05
- learning rate 1e-5 with cosine decay
- prompt masked, sequences up to 4,096 tokens
- 4,000 iterations, a checkpoint and validation score every 400

**If you change `iters` or `grad_accumulation_steps`:** keep warm-up plus decay steps (50 + 950 in run3) equal to `iters` ÷ `grad_accumulation_steps`, which is the number of optimiser updates.

### Step 5. Train (about 2 hours for 4,000 iterations)

```bash
caffeinate -i bash finetune/train.sh
```

- Keep the Mac **open, on mains power and cool**. In the pilot, sleep and overheating paused training for about 40
  minutes.
- The script refuses to overwrite an adapter folder that already holds a trained adapter.
- **Watch** `finetune/reports/run4/run4_training.log`. A validation line appears every 400 iterations.
  - **Good:** validation loss keeps falling.
  - **Memorising:** training loss is far below validation loss, and validation stops falling. Stop, or take an
    earlier checkpoint.

### Step 6. Adopt the best checkpoint

The adapter folder holds `0000400_adapters.safetensors` … `0004000_adapters.safetensors` and `adapters.safetensors`
(the last). The app loads `adapters.safetensors`. If the best validation loss was at an earlier step (run3: step
3,600, 0.007):

```bash
cd <adapters>/mas610-run4
mv adapters.safetensors adapters_final.safetensors
cp 0003600_adapters.safetensors adapters.safetensors
```

### Step 7. Evaluate against the base model and the current adapter

```bash
python -m finetune.evaluate test --adapters base run3 run4    # held-out examples
python -m finetune.evaluate retrieve                          # once: the app's evidence (uses Qwen3 8B; GPU must be free)
python -m finetune.evaluate app --adapters base run3 run4     # answers on the app's evidence, scored as the app would
python -m finetune.evaluate report                            # finetune/reports/run4/run4_eval.md
```

**Adopt the new adapter only if it beats the current one on the `app` evaluation.** Run3 against run2 there:

- 22/23 fundamentals, against 20/23
- 11/14 scored answers, against 8/14

### Step 8. Register the adapter in the app

Add an entry under `"disk"` in `models.json`:

```json
"disk:qwen3-4b-mas610-run4": {
  "roles": ["answer"], "name": "Qwen3 4B · MAS610 fine-tune (run4)", "images": false,
  "backend": "mlx", "scopes": ["mas610"],
  "filename": "<models>/Qwen3-4B-4bit",
  "adapter": "<adapters>/mas610-run4",
  "description": "LoRA fine-tune of Qwen3 4B (MLX) · text and table results"
}
```

1. Restart `python -m server` and Streamlit.
2. The model appears only in MAS610 workspaces. The chat picks the newest MAS610 model unless someone chose another.
3. Qwen3 8B keeps writing the SQL automatically.

### Step 9. Test in the chat

Run the acceptance questions U1–U8 in [MAS610_README.md](MAS610_README.md) section 7.5, with **Judge** ticked.
Keep the previous adapter's entry until the new one passes.

### Step 10. Using the base model instead

- **In the app:** choose **Qwen3 8B** in the model list. It is the strongest base model here, and the default
  outside MAS610.
- **In evaluation:** `--adapters base` runs the 4B base model with no adapter. The app's MLX entries need an
  adapter.
- **For Linux servers:** merge the adapter into the base model, then re-evaluate (fine-tuning guide section 9):

  ```bash
  python -m mlx_lm fuse --model <models>/Qwen3-4B-4bit --adapter-path <adapters>/mas610-run4 --save-path <out> --dequantize
  ```

---

## 6. Start everything and check it works

```bash
python run_local.py                      # Streamlit, all workspaces: http://127.0.0.1:8501
python -m server                         # MAS610 chat: http://127.0.0.1:8010 (after npm run build in web/)
```

| Check | Expect |
| --- | --- |
| `python -m unittest discover -s tests` | `OK` (365 tests on 25 Dec 2026) |
| `python -m rag_core.suite_run data/mas610 data/questions/mas610.json --no-answer` | Right source in the top 5 for the scored questions |
| `python -m prep.mas610_lineage` | Every sample cell `ok` |
| MAS610 chat: *What makes up fixed deposits of resident natural persons, all currencies, in B2 Annex 2 Part I?* | J9 = 76 S$'000, with the synthetic-data note |
| Streamlit Ask, any other workspace | Answer with clickable citations |

## When something goes wrong

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| "Rebuild the dataset" message | A source file changed | Build again (section 3) |
| A model is missing from the list | File not in `.models/`, wrong path in `models.json`, or a MAS610-only model outside MAS610 | Check the path; restart |
| Chat shows "dataset profile" settings you did not expect | Profile in `retrieval_profiles.json` | Change the profile, or use **Techniques** for one question |
| Workspace not found in the chat | Workspace name is not MAS610, or the server was started before the change | Check in Streamlit; restart `python -m server` |
| Training stalls | The Mac slept or overheated | Wake it, keep it cool; training resumes |
| Port in use | Another app on 8000 or 8501 | `python -m server --port 8765`; Streamlit `--server.port` |

## Read next

- [USER_GUIDE.md](USER_GUIDE.md): the Streamlit workbench, screen by screen.
- [MAS610_README.md](MAS610_README.md): deploying and testing the MAS610 assistant in the organisation.
- [MAS610_LEARNING_GUIDE.md](MAS610_LEARNING_GUIDE.md): how it works, in twelve lessons.
- [MAS610_FINETUNE_GUIDE.md](MAS610_FINETUNE_GUIDE.md): fine-tuning in depth.
- [FAQ.md](FAQ.md): short answers.
