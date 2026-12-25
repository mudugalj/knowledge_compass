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

**Paths are absolute in three files.** Change them on a new machine:

- `finetune/configs/run3.yaml`: `model`, `data`, `adapter_path`
- `finetune/train.sh`: `PY`, `OUT`
- `finetune/evaluate.py`: `BASE`, `ADAPTERS`

## 2. Build the training data

```bash
cd or/work && source ../../.venv-rag/bin/activate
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

**Tuning note for the next run.** The schedule's decay length is 950 steps, so the learning rate reaches its floor
around step 1,000 and stays there for the remaining 3,000 steps. Validation loss still improved (0.015 at step
1,600, 0.007 at step 3,600). Next time, try decay steps close to `iters`, or fewer `iters`, and compare.

## 4. Train

```bash
caffeinate -i bash finetune/train.sh       # refuses to overwrite an existing adapter folder
```

Keep the Mac **awake, open, on mains power and cool**. In the pilot the Mac slept, and a "thermal emergency" in
dark wake paused training for about 40 minutes. `caffeinate -i` stops idle sleep, but not lid-close sleep.

What to watch in `finetune/reports/run3_training.log`, and in `run3_loss.md` (written at the end):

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

- [ ] New adapter folder name (`mas610-run4`); paths updated in the three files.
- [ ] `build_data` run; leakage and data-stats reports read.
- [ ] Learning-rate decay matched to `iters`.
- [ ] Mac awake, cool and on power, or run on a dedicated machine.
- [ ] Best-validation checkpoint adopted.
- [ ] `app` evaluation against the current adapter and the base model.
- [ ] Registered in `models.json`, tested in the chat with U1–U8, results added to the run's report.
