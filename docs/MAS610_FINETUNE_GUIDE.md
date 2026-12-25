# MAS610 fine-tuning guide: train an adapter, evaluate it, use it, or use the base model

Written for: the engineer who trains the next MAS610 adapter or runs the base model instead, on the development Mac
or later in the organisation. Step by step, with the reasons. The run3 design and results are in
[MAS610_FINETUNE_RUN3.md](MAS610_FINETUNE_RUN3.md); background on why run2 failed is in
[MAS610_RELIABILITY_GUIDE.md](MAS610_RELIABILITY_GUIDE.md) section 7.

---

## 0. Decide first: do you need a fine-tune at all?

| You want | Use |
| --- | --- |
| Correct facts (cells, counts, rules, values) | **Not fine-tuning.** Tables, SQL and the knowledge layer give them exactly. Fix retrieval or the data |
| The model to answer the app's way: short, cited, numbers copied, refuses when evidence is missing | A **LoRA adapter** on a small base model (run3) |
| The best answers with no training | The **base models**: Qwen3 8B (default answer and SQL writer) |

Teach behaviour, never facts. Run2 learned facts by heart and failed in the app. Run3 learned behaviour and
answers better there: 11/14 scored answers against run2's 8/14, and 22/23 fundamentals against 20/23.

## 1. What you need

| Item | Pilot setup |
| --- | --- |
| Machine | Apple Silicon Mac. The pilot Mac has 48 GB; training the 4B adapter used about 4 GB and took about 2 h for 4,000 steps |
| Runtime | `pip install "mlx-lm==0.32.2" "mlx==0.33.0"` into the project environment |
| Base model | Qwen3 4B, 4-bit MLX conversion, in a folder (pilot: `…/LLM_FineTuning/models/Qwen3-4B-4bit`) |
| Adapters folder | One folder per run (pilot: `…/LLM_FineTuning/adapters/mas610-run3`) |
| Project data | The MAS610 dataset built (`.rag/`), the taxonomy, and the knowledge layer (`data/mas610_kl/`) |

To make the base model folder from Hugging Face (downloads about 8 GB, then writes about 2.3 GB):

```bash
python -m mlx_lm convert --hf-path Qwen/Qwen3-4B -q --mlx-path <models>/Qwen3-4B-4bit
```

**Paths and the run name are settings, not code.** Set them in the shell; nothing needs editing:

| Setting | Default | Used for |
| --- | --- | --- |
| `FT_RUN` | `run3` | The run's name. Data `finetune/data/<run>`, adapter `<FT_ADAPTERS>/mas610-<run>`, reports `finetune/reports/<run>/` (run3's stay in `finetune/reports/`) |
| `FT_BASE` | `~/Documents/ChatGPT/LLM_FineTuning/models/Qwen3-4B-4bit` | The MLX base model folder |
| `FT_ADAPTERS` | `~/Documents/ChatGPT/LLM_FineTuning/adapters` | The folder holding one sub-folder per run |
| `FT_CONFIG` | `finetune/configs/run3.yaml` | Training settings (section 3) |

```bash
export FT_RUN=run4 FT_BASE=/models/Qwen3-4B-4bit FT_ADAPTERS=/models/adapters
python -m finetune.settings          # prints what the run will read and write
```

`train.sh` passes the base model, data and adapter folder to `mlx_lm` on the command line, so they replace the
paths written in the config file. The defaults reproduce the pilot.

## 2. Build the training data

```bash
cd knowledge_compass && source .venv/bin/activate
python -m finetune.build_data              # about 2 min → finetune/data/run3/{train,valid,test}.jsonl
python -m unittest tests.test_finetune_data
```

**What it builds:** examples in the exact prompt the app sends:

- six numbered passages, a SQL result, a cell lookup, or a knowledge-layer tool result
- a target answer that cites `[S#]`, copies the numbers and says what is missing

Run3 had 2,542 training, 199 validation and 377 test examples, in ten families.

**Check before training:**

- `finetune/reports/leakage.md`. No evaluation question, cell or fact may be in the training data. Whole reports
  are held out.
- `finetune/reports/data_stats.md`. Families should be balanced, and some examples should be refusals.

## 3. Training settings (`finetune/configs/run3.yaml`)

| Setting | Run3 | Why |
| --- | --- | --- |
| `fine_tune_type` | `lora` | Trains a small adapter; the base model stays unchanged |
| `num_layers` | 16 | LoRA on the top 16 layers |
| `lora_parameters` | rank 16, dropout 0.05, scale 20 | Enough capacity for behaviour; dropout against memorising |
| `max_seq_length` | 4096 | Six passages plus a table fit |
| `mask_prompt` | true | Learn the answer, not the evidence |
| `batch_size` × `grad_accumulation_steps` | 1 × 4 | Fits memory; effective batch of 4 |
| `learning_rate`, `lr_schedule` | 1e-5, cosine with 50 warm-up steps | Gentle, so the base model's language stays intact |
| `iters`, `save_every`, `steps_per_eval` | 4000, 400, 400 | A checkpoint and a validation score every 400 steps |

**Steps and updates.** With `grad_accumulation_steps: 4`, 4,000 iterations are 1,000 optimiser updates. The cosine
schedule counts updates: 50 warm-up plus 950 decay steps cover exactly those 1,000. If you change `iters` or the
accumulation, change the decay steps to match.

## 4. Train

```bash
FT_RUN=run4 caffeinate -i bash finetune/train.sh   # refuses to overwrite a trained adapter
```

It also stops, with a message, if the base model folder or the run's training data is missing.

Keep the Mac **awake, open, on mains power and cool**. In the pilot the Mac slept, and a "thermal emergency" in
dark wake paused training for about 40 minutes. `caffeinate -i` stops idle sleep, but not lid-close sleep.

What to watch in `<reports>/<run>_training.log`, and in `<run>_loss.md` (written at the end):

- **Validation loss going down:** good.
- **Training loss far below validation loss, and validation flat or rising:** memorising. Stop, or take an earlier
  checkpoint.

## 5. Choose the checkpoint

Training writes `0000400_adapters.safetensors` … `0004000_adapters.safetensors` and a final
`adapters.safetensors` in the adapter folder. The app loads `adapters.safetensors`.

1. Find the step with the lowest validation loss in the log (run3: step 3,600, 0.007).
2. If it is not the last step, keep the final file and adopt the best one:

   ```bash
   cd <adapters>/mas610-run4
   mv adapters.safetensors adapters_final.safetensors
   cp 0003600_adapters.safetensors adapters.safetensors
   ```

## 6. Evaluate: base vs old adapter vs new adapter

```bash
python -m finetune.evaluate test --adapters base run2 run3   # held-out test split
python -m finetune.evaluate retrieve                         # once: the app's evidence for the question files
python -m finetune.evaluate app --adapters base run2 run3    # answers on that same evidence, scored
python -m finetune.evaluate report                           # finetune/reports/run3_eval.md
```

For a new run, set `FT_RUN` first: the test split is then the run's own data, results go to its reports folder, and
`--adapters` accepts `base` plus every trained run in `FT_ADAPTERS`, e.g. `--adapters base run3 run4`. The app's
evidence (`retrieve`) is shared by all runs, so it only needs to be fetched once.

- `base` is the 4B model with no adapter: the baseline every adapter must beat.
- `retrieve` loads the embedding model and Qwen3 8B, the SQL writer. Run it when nothing else is using the GPU.
- The `app` evaluation decodes exactly as the app does, so its scores predict the chat.

**Adopt a new adapter only if it beats the current one on the `app` evaluation.** A better test-split score alone
is not enough.

## 7. Use the adapter in the app

Add it to `models.json` under `"disk"`:

```json
"disk:qwen3-4b-mas610-run3": {
  "roles": ["answer"], "name": "Qwen3 4B · MAS610 fine-tune (run3)", "images": false,
  "backend": "mlx", "scopes": ["mas610"],
  "filename": "<models>/Qwen3-4B-4bit",
  "adapter": "<adapters>/mas610-run3",
  "description": "LoRA fine-tune of Qwen3 4B (MLX) · text and table results"
}
```

1. Restart the API (`python -m server`) and Streamlit.
2. The model appears only in workspaces whose name contains MAS610 (`"scopes"`).
3. The chat picks the newest MAS610 model (run3 after run2), unless a person chose another one.
4. Qwen3 8B still writes the SQL automatically, because an adapter is not trained for SQL.
5. Keep the old entry until the new one has been tested in the chat with the acceptance script in
   [MAS610_README.md](MAS610_README.md) section 7.5.

## 8. Use a base model instead

| Base model | How | When |
| --- | --- | --- |
| **Qwen3 8B** (GGUF, `.models/Qwen3-8B.gguf`) | Already registered, and the default for other workspaces. Pick it in the chat's model list | Best general quality; slower |
| **Qwen3.5 4B** (`.models/Qwen3.5-4B`) | Already registered | Smaller; reads PDF images |
| **Qwen3 4B base** (MLX) | Evaluation only: `--adapters base` | Baseline for adapters. The app's MLX entries require an adapter today |

To make Qwen3 8B the default answer model in the chat, choose it once in the chat; the choice is saved per
browser. To make it the default for everyone, remove the fine-tuned entries from `models.json`.

## 9. Moving to the organisation's servers

MLX runs only on Apple Silicon. For Linux GPU servers:

```bash
python -m mlx_lm fuse --model <models>/Qwen3-4B-4bit --adapter-path <adapters>/mas610-run3 \
    --save-path <out>/qwen3-4b-mas610-run3 --dequantize
```

1. Fuse the adapter into the base model, as above.
2. Serve the merged model with vLLM, or convert it to GGUF with llama.cpp's conversion script and serve it with
   llama.cpp.
3. Register it in `models.json` as a normal disk model, without `backend` and `adapter`.
4. **Re-run the `app` evaluation.** Converting and re-quantising can change answers, so the Mac results do not
   carry over automatically.

## 10. Checklist for the next run

- [ ] New run name (`FT_RUN=run4`); `FT_BASE` and `FT_ADAPTERS` set; `python -m finetune.settings` checked.
- [ ] Own examples (if any) in `finetune/my_examples/`; `build_data` run; no rejected examples left; leakage and
      data-stats reports read.
- [ ] Warm-up plus decay steps equal `iters` ÷ `grad_accumulation_steps`.
- [ ] Mac awake, cool and on power, or run on a dedicated machine.
- [ ] Best-validation checkpoint adopted.
- [ ] `app` evaluation against the current adapter and the base model.
- [ ] Registered in `models.json`, tested in the chat with U1–U8, results added to the run's report.

## 11. Fine-tune on your own

For someone training their own adapter without changing code. Read sections 0 and 1 first: a fine-tune teaches the
model **how to answer** (cite, copy numbers, refuse when the evidence is missing). Facts come from the documents,
tables and knowledge layer at question time, never from training.

**Step 1. Set up (once).** An Apple Silicon Mac, the project installed, `mlx-lm` installed, the base model folder
made (section 1), and the MAS610 dataset built in the app (`.rag/`), because the training passages are taken from
its index.

**Step 2. Choose a run name and folders.**

```bash
cd ~/Documents/knowledge_compass && source .venv/bin/activate
export FT_RUN=run4 FT_BASE=<models>/Qwen3-4B-4bit FT_ADAPTERS=<adapters>
python -m finetune.settings
```

Use a new name for every run. Existing adapters are never overwritten.

**Step 3. Add your own examples (optional).** Put one or more `.jsonl` files in `finetune/my_examples/`, one example
per line. Start from [finetune/my_examples_sample.jsonl](../finetune/my_examples_sample.jsonl):

```json
{"question": "Should a bank that only participates in a syndicated loan report it as a syndicated loan?",
 "evidence": [{"source": "FAQ_MAS610_1003_3_Dec_2024.md · Appendix A1 Annex-1 Q3 (page 4)",
               "text": "In a syndicated loan arrangement, banks can be the lead, agent or participant. ..."}],
 "answer": "Yes. ... a participating bank reports the balances under “syndicated loans” [S1]."}
```

(Shown over several lines here; in the file each example is one line.)

| Field | Required | Meaning |
| --- | --- | --- |
| `question` | yes | What a user would ask |
| `evidence` | yes | The passages the app would retrieve, in order: `source` (where it comes from) and `text` (copied exactly) |
| `answer` | yes | The answer you want. Cite passages as `[S1]`, `[S2]` by their position in `evidence`. Every number must appear in the evidence |
| `refusal` | no | `true` when the right answer is "the evidence does not say" |
| `reports`, `cells` | no | e.g. `["B2_2_I"]`, `[["B2_2_I", "J9"]]`: used by the leakage check |
| `split` | no | `train`, `valid` or `test`. Without it, examples are split by a hash |

Good examples:

- Copy passages **from the real documents**, not from memory. Mix in one or two unrelated passages, so the model
  learns to pick the right one.
- Include refusals: questions the evidence does not answer.
- Never use the evaluation questions in `data/questions/mas610.json` or `mas610_fundamentals.json`, or close
  rewordings of them: the leakage check rejects them, because the evaluation would then measure memory.
- Never put customer data in examples. Use synthetic records, as the pilot does.

**Step 4. Build the training data (about 2 minutes).**

```bash
python -m finetune.build_data          # for any run except run3, also reads finetune/my_examples/
```

It prints how many of your examples were read and lists each rejected one with its file, line and reason:

| Reason | Fix |
| --- | --- |
| `leaks into the evaluation` | The question, cell or fact is in an evaluation question. Change or drop the example |
| `citation out of range` | An `[S#]` number is larger than the number of passages |
| `no citation` | A non-refusal answer must cite at least one passage |
| `number or code not in evidence` | A number or code in the answer is not in the passages. Copy it from the evidence |

Run it again until nothing is rejected. Each file counts as one question template, and no template may exceed 10%
of the training set, so split a large file by kind of question. The run3 examples are built as well, so your
examples add to them rather than replace them. Use `--no-examples` to leave yours out, or `--examples <folder>` to
read another folder.

**Step 5. Check the reports.** `finetune/reports/<run>/leakage.md` (including a "Your own examples" section) and
`data_stats.md`.

**Step 6. Train.** If the training set is a very different size from run3's 2,542 examples, copy
`finetune/configs/run3.yaml`, adjust `iters` and the schedule (section 3), and set `FT_CONFIG` to the copy.

```bash
caffeinate -i bash finetune/train.sh
```

**Step 7. Pick the checkpoint and evaluate** against run3 and the base model (sections 5 and 6):

```bash
python -m finetune.evaluate test --adapters base run3 run4
python -m finetune.evaluate app --adapters base run3 run4
```

**Step 8. Register and test** (section 7): a new `models.json` entry pointing at `<adapters>/mas610-run4`, then the
acceptance script U1–U8 in the chat. Keep run3 registered until the new run beats it.

## 12. What each run was trained on

Training data is text: the prompt the app sends (system rules, numbered passages, the question) and the answer we
want. It is not embeddings. Embeddings are only used for search; the training passages are the same chunks the
app's `mas610` index returns, so the model is trained on what it will see at question time.

**`data/jsons` has never been used for training.** No training script reads it, and a check of every training file
of every run (25 Dec 2026) found none of its 15 files' names or text in any of them.

| Run | Examples (train / valid / test) | Built from | Built by |
| --- | --- | --- | --- |
| run1 | 53 / 2 / 5 | 60 questions from an earlier accuracy test set (56 about reports, 4 about the Notice), answered from the MAS610 taxonomy | `LLM_FineTuning/scripts/prepare_mas610_training.py` |
| expanded-v1 | 664 / 58 / 52 | run1, plus 600 taxonomy questions (data type and XML path of report elements), 57 follow-ups and 57 "not in the taxonomy" answers | `…/scripts/expand_mas610_training.py` |
| run2 | 925 / 58 / 52 | expanded-v1, plus 261 short "I need the taxonomy record to verify this" answers. Questions only, with no evidence in the prompt, which is why it learned facts by heart | `…/scripts/prepare_mas610_run2.py` |
| run3 (in the app) | 2,542 / 199 / 377 | The app's own prompt format, from: the taxonomy, report overview, template formulas and XSD enumerations (`data/mas610/reference/`); the FAQ, Guidelines, Banking Act and glossary chunks of the `mas610` index; the app's cell lookup; and the knowledge layer with synthetic bank data (`data/mas610_kl/`, plus generated variants in `finetune/data/synthetic_kl/`). Some passages named `uploads/notes_N.md` are made-up text with planted instructions, to teach the model to ignore them | `finetune/build_data.py` |

The run1, expanded-v1 and run2 data are in `~/Documents/ChatGPT/LLM_FineTuning/real_data/`; run3's is in
`finetune/data/run3/`, with each example's family, reports and sources in the `*.meta.jsonl` files. Each adapter
folder's `adapter_config.json` records the data folder it was trained on.

