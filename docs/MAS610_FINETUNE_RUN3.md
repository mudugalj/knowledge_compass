# MAS610 fine-tune run 3: teaching the 4B model to read evidence, not to remember facts

Written for: the people who review the MAS610 assistant (regulatory reporting, data and engineering) and anyone who
trains the next adapter. It explains what `mas610-run3` was trained on and why, how the evaluation questions were kept
out, how it was trained, and how it compares with `mas610-run2`.

Related: [MAS610_RELIABILITY_GUIDE.md](MAS610_RELIABILITY_GUIDE.md) section 7 (why run2 failed and the recommended
next run), [MAS610_CELL_AGENT.md](MAS610_CELL_AGENT.md) (the four knowledge layers) and
[MAS610_KNOWLEDGE_LAYER.md](MAS610_KNOWLEDGE_LAYER.md) (the tools the new examples are built from).

---

## 1. The idea in one paragraph

Run2 memorised one-line answers to five question templates and had never seen the app's evidence format, so in the
app it looped, dropped numbers and never refused. Run3 is trained on **behaviour**, not facts: given the exact prompt
the app sends (six numbered passages, a SQL result, a cell lookup or a knowledge-layer tool result), answer in one or
two sentences, cite `[S#]`, copy every number from the evidence, pick the right passage among distractors, never
calculate, and say what is missing when the evidence does not answer. The facts stay in the tables, where SQL reads
them exactly; the brief's two rules (*the database calculates, the model never does* and *missing information is
said, not guessed*) are written into the target answers.

## 2. From the four knowledge layers to the training set

```mermaid
flowchart LR
    classDef layer fill:#eef3fb,stroke:#3a5da8,color:#123
    classDef step fill:#fff7e0,stroke:#b38f00,color:#321
    classDef out fill:#d9f2e3,stroke:#2e7d4f,color:#123
    subgraph L["Knowledge sources (deterministic)"]
        T["① Taxonomy<br/>taxonomy · report_overview<br/>template_formulas · xsd_enumerations"]:::layer
        O["② Ontology<br/>ontology.yaml rules R1–R6, R2a<br/>FAQ · Guidelines · Notice"]:::layer
        S["③ Semantic layer<br/>metrics.yaml · get_cell_value<br/>(SQL shown, DuckDB computes)"]:::layer
        K["④ Facts graph<br/>get_lineage<br/>[EXAMPLE] data + 14 variants"]:::layer
    end
    subgraph P["finetune/build_data.py"]
        E["Evidence rows built the app's way<br/>cell_evidence · SqlResult.as_text<br/>.rag index chunks · knowledge tools"]:::step
        F["10 families, varied phrasing<br/>answers cite [[key]], numbers read<br/>from the passage"]:::step
        R["numbered_evidence + prompt()<br/>SYSTEM, [S1]…[S6]"]:::step
        X{"Leakage filter<br/>near-duplicate · eval cell ·<br/>eval fact · held-out reports"}:::step
        V{"Validation<br/>rag_core ungrounded() = none<br/>citations in range"}:::step
    end
    T --> E
    O --> E
    S --> E
    K --> E
    E --> F --> R --> X --> V
    V --> TR["train.jsonl"]:::out
    V --> VA["valid.jsonl<br/>3 reports + variant v12"]:::out
    V --> TE["test.jsonl<br/>6 unseen reports + v13, v14"]:::out
    X -. "76 excluded" .-> D["finetune/reports/leakage.md"]
```

Every passage is produced by the same code the app uses, so the model trains on what it will see:

| Passage | Built by | Example label |
| --- | --- | --- |
| Exact cell lookup | `rag_core.bigdata.cells.cell_evidence` (the app's function) | `Cell lookup J9 B2_2_I::cell` |
| SQL result | DuckDB over the reference Parquet files, rendered by `SqlResult.as_text` | `reference/taxonomy.parquet::sql` |
| FAQ, Guidelines, Notice, glossary, narrated overview rows | the chunks of the app's own `mas610` index in `.rag` | `notices_announcements/FAQ_MAS610_1003_3_Dec_2024.md::line=136` |
| Rules, metric value, lineage | stream C's `get_definition_tool`, `get_cell_value_tool`, `get_lineage_tool` | `Knowledge layer · get_lineage B2_2_I!J9 2025-01-31::get_lineage` |

The user turn is exactly `prompt(question, numbered_evidence(rows), [])` from `rag_core/generation/prompt.py`, with
`<|` escaped as `LocalChat.answer` does; the system turn is `SYSTEM`. A test rebuilds every prompt and checks it is
identical.

## 3. The data families

Counts after leakage control and validation (`finetune/reports/data_stats.md`). Letters follow the task brief:
(a) grounded answers, (b) SQL results, (c) refusals, (d) distractors, (e) semantic meaning, (f) rules, (g) metrics,
(h) lineage, (i) residency traps.

| Family | train | valid | test |
| --- | --- | --- | --- |
| cell_lookup | 520 | 39 | 80 |
| distractor | 273 | 28 | 59 |
| grounded_doc | 213 | 10 | 29 |
| lineage | 191 | 16 | 32 |
| metric | 261 | 22 | 44 |
| refusal | 200 | 21 | 21 |
| residency_trap | 63 | 3 | 1 |
| rules | 79 | 4 | 4 |
| semantic_meaning | 209 | 16 | 23 |
| sql_result | 533 | 40 | 84 |
| **total** | 2542 | 199 | 377 |

| Share of train | Kind (guide 7.3 target) |
| --- | --- |
| 21% SQL results, plus 2% SQL-vs-sample-rows distractors | SQL result among other passages (30%) |
| 20% cell lookups, 8% semantic meaning | exact cell lookup (20%) |
| 8% FAQ, Guidelines and overview prose, 4% FAQ with same-appendix distractors | Notice, FAQ, Guidelines prose (20%) |
| 11% distractors in all (same cell in another report 4%, FAQ of the same appendix 4%, SQL vs sample rows 2%, planted instruction 1.5%) | several passages with distractors (15%) |
| 8% refusals, plus "not recorded" and never-compute answers in other families | refusals (15%) |
| 23% knowledge layer: rules 3%, metrics 10%, lineage 8%, residency 2% | new in run3 (phase 2) |

Prose is below the 20% target because the corpus has 312 FAQ questions and 78 guidelines; generating more would
repeat the same sections. No question template is above 10% of the training split (largest: semantic meaning,
8%). Answers are short: median 43 tokens.

One example of each (evidence shortened):

| Family | Question | Target answer |
| --- | --- | --- |
| (a) cell lookup | Which input cells add up to D3_2_III_IV_V cell F85? | Cell **F85** (TOTAL) is calculated as `=SUM(F81:F84)` [S1]. Its inputs are F81 ((a) < 5 years); F82 ((b) 5 years to <10 years); F83 …; F84 ((d) 15 years or more) [S1]. |
| (a) document | What do the Guidelines say about Counterparty Classification - Non-bank Financial Institution? | **Counterparty Classification - Non-bank Financial Institution:** Export credit agencies should be reported as "Non-bank Financial Institution" if they do not meet the definition of "Banks" … [S2] It applies to All reporting forms [S2]. |
| (b) SQL result | Count the taxonomy cells of F_2. | **532** cells. The query counts every taxonomy row with report = 'F_2' [S1]. |
| (c) refusal | What does report QX7 contain? | The evidence does not contain a report called QX7: the report overview has no row for it [S1]. Check the report code. |
| (d) distractor | How many cells are mapped for L_2 in total? *(SQL result next to narrated overview rows of other reports: the "368 cells" trap)* | **11** cells [S1]. That is the exact count over the whole taxonomy for report = 'L_2'; the narrated overview rows are other reports and are not used. |
| (e) semantic meaning | Explain what B2_2_I!J29 holds. | **B2_2_I J29** is the **Demand deposits** row under the **Others** column, in the section … of *Deposits and Balances by Type and by Source of Non-Bank customers* [S1]. Its dimensions are Deposits: Demand Deposits; Residency: Non - Resident; OtherCurrencies: All Currencies [S1]. It is submitted as XML element `B2_2_I_Other_Amount` [S1]. |
| (f) rules, two sources | Is a customer in B2_2_I!H31 resident because of where they work? | By where the person lives (or intends to live), not by the place of work or source of income [S2]. This FAQ clarification of 3 Dec 2024 is rule R2a, which refines R2 [S1]; under R2 the Guidelines put the country … where the person lives first, then place of work, then main source of income [S3]. |
| (g) metric | Explain how B2_2_I!J19 is worked out for 2025-02-28. | **10 S$'000** for B2_2_I!J19 on 2025-02-28 [S1]. DuckDB computes it with the registered metric **deposit_balance_sgd_thousand** … [S1]. 1 contributing record [S1]. The metric is draft, not certified, so this is not a reported figure [S1]. |
| (g) never compute | What is B2_2_I!B39 as a share of B2_2_I!I43? | The evidence gives B2_2_I!B39 = 5 S$'000 [S1] and B2_2_I!I43 = 400 S$'000 [S2], but no combined figure. I do not calculate figures myself: the database does, through a registered metric … |
| (h) lineage | Which deposits make up B2_2_I!H40? | **1 deposit** makes up B2_2_I!H40 on 2025-03-31 [S1]: D513 (100,000.00 SGD, customer C502, NON_RESIDENT): 100 [S1]. They add up to 100 S$'000, matching the cell value [S1]. Customer names are masked. Not included: D505 of C500: residency missing [S1]. |
| (i) residency trap | Customer C501 is not a Singapore citizen. Why is deposit D518 counted in B2_2_I!J10? | Because the table follows residency, not citizenship. The lineage records C501 as RESIDENT [S1], and residency is decided by where the person lives (or intends to live) … [S2]. |

**Why synthetic variants.** The pilot data has six deposits, so the pilot cell is always 76. Trained on that alone,
the model would learn "J9 = 76". `finetune/families_kl.py` writes 14 small synthetic banks
(`finetune/data/synthetic_kl/v01`–`v14`, manifest `synthetic: true`, residency set from where the customer lives,
about 5% of persons with residency missing so the exception list appears) and runs the knowledge-layer tools over
each. The model sees a different value every time and can only get it right by copying. Synthetic use is recorded in
the metadata (`synthetic: true`, `variant`), never in the answer text; the tool's own warning line stays in the
evidence.

## 4. Keeping the evaluation questions out

`data/questions/mas610.json` (62) and `mas610_fundamentals.json` (23) are never trained on. Details and counts are in
[finetune/reports/leakage.md](../finetune/reports/leakage.md).

| Rule | What it excludes | Excluded |
| --- | --- | --- |
| Near-duplicate question | Jaccard overlap ≥ 0.6 of normalised content tokens with any evaluation question | 23 |
| Same target cell | A1 (the cover sheet, eight evaluation questions), B1 C8/C9/C10/C19/C29/D12, B2_1 E8, B2_2_I D8/E8 | 30 |
| Same fact | Counts and attributes the evaluation checks: every ranking over all reports, D3_1_II/D2_I/I_FX_IR_I/B1/B2_2_I cell counts, B2 family totals, B1/B2/B2_1 frequency, B2_1 dimensions … (`RESERVED_FACTS`, with question ids) | 23 |
| Held-out reports | B2_4, B3_2_I, C1_3, D2_II, D3_1_III, H_1 only in test; B2_2_II, D2_III, D4_I only in validation. Knowledge-layer examples split by synthetic variant (v13, v14 test; v12 valid) | – |

`tests/test_finetune_data.py` re-checks all of this on the written files.

## 5. Training

| Setting | run2 | run3 | Why (guide 7.3 unless marked) |
| --- | --- | --- | --- |
| Start from | mas610-expanded-v1 | **base Qwen3-4B-4bit** | the earlier adapters carry the one-line template habit |
| Data | 925 one-line examples, no system prompt | **2,542 train / 199 valid / 377 test**, the app's exact prompt and SYSTEM | train what the app sends |
| Layers / rank / scale / dropout | 8 / 8 / 20 / 0 | **16 / 16 / 20 / 0.05** | longer mixed evidence; a little dropout |
| Max sequence | 1,024 | **4,096** | longest example 3,554 tokens (median 1,072); nothing is cut off |
| Learning rate | 5e-6 constant | **1e-5, 50 warm-up updates, cosine to 1e-7** | |
| Batch | 1 | **1 × 4 accumulation** | steadier updates |
| Iterations | 925 (1 epoch) | **4,000 (1.57 epochs, 1,000 updates)** | *differs from 7.3 (2 epochs)*: 2 epochs would take ~1.8 h on this Mac; the curve was flat from iteration 1,600 |
| Prompt masking / grad checkpoint | on / off | **on / on** | loss on the answer only; fits 4,096 tokens |
| Thinking | off | **off** | the Qwen3 template renders the target as `<think>\n\n</think>\n\n<answer>`, the same empty block `generate_mlx` puts in the prompt |
| Checkpoint kept | last | **lowest validation loss (iteration 3,600)**; the last one is kept as `0004000_adapters.safetensors` | |

Config with a reason on every line: `finetune/configs/run3.yaml`. Trainable parameters: 14.7 M (0.37%).
Wall time 07:10–09:20 (2 h 10 min), including about 50 minutes lost when the Mac went to sleep, once for thermal
reasons; at full speed it runs at about 1 s per iteration (~70 minutes for the run).

**Loss curve** (`finetune/reports/run3_loss.md`, `run3_loss.csv`, full log `run3_training.log`):

```text
    1 val  3.007 ████████████████████████████████████████
  400 val  0.262 ███
  800 val  0.076 █
 1200 val  0.051 █
 1600 val  0.015 █
 2000 val  0.023 █
 2400 val  0.020 █
 2800 val  0.023 █
 3200 val  0.020 █
 3600 val  0.007 █   ← kept
 4000 val  0.011 █
```

Validation loss falls from 3.0 to below 0.05 in the first 1,200 iterations and then stays between 0.007 and 0.023.
It does not rise, so there is no sign of over-fitting within 1.6 epochs. The validation split is three unseen
reports and an unseen synthetic bank, so the low loss means the behaviour transfers, not that the facts were
memorised. A loss this low still says only that the model reproduces the target *style*. Section 6 tests whether
the answers are right.

## 6. Results: run2 vs run3

Full tables: `finetune/reports/run3_eval.md`. Both adapters were decoded exactly as the app decodes them.

**Held-out test split** (377 examples, including six reports never seen in training):

| Measure | run2 | run3 |
| --- | --- | --- |
| Cites the right passage | 365/375 (97%) | **375/375 (100%)** |
| States the key facts | 183/272 (67%) | **270/272 (99%)** |
| Numbers copied exactly | 80/172 (47%) | **169/172 (98%)** |
| No number or code outside the evidence | 362/377 (96%) | **377/377 (100%)** |
| Refuses when it should | 9/21 (43%) | **17/21 (81%)** |
| Refuses when it should not | 6/356 (2%) | **0/356 (0%)** |

The largest gains are in the families run2 never saw: semantic meaning (0% → 100%), rules (0% → 100%), cell
lookup (53% → 100%), metric (59% → 100%) and lineage (36% → 92%).

**The app's own question files.** These use the same cached evidence for both models, scored by `rag_core.suite`:

| File | Measure | run2 | run3 |
| --- | --- | --- | --- |
| Fundamentals (23) | answers correct | 20 | **22** |
| Fundamentals | answers with ungrounded numbers or codes | 0 | 0 |
| MAS610 (14 scored) | answers correct | 8 | **11** |
| MAS610 | answers with ungrounded numbers or codes | 1 | 2 |
| MAS610 | refuses the five should-refuse questions (55, 56, 58–60) | 3/5 | **5/5** |

**What run3 still gets wrong:**

- **fund-06** (expected 3), which run2 answered correctly.
- **Two answers with a number or code not found in the evidence** on the full MAS610 file. The app's ungrounded
  check flags these under the answer.
- **4 of 21 should-refuse test examples** were answered instead of refused.

## 7. Should we adopt run3?

**Yes, as the default answer model for the MAS610 chat, with Qwen3 8B kept as the SQL writer and as the
alternative in the model list.**

- **Better on every measure that matters in the app:** right passage, key facts, exact numbers, refusals, and the
  app's own question files (22/23 and 11/14, against 20/23 and 8/14).
- **What we know stays open:**
  - one fundamentals regression (fund-06)
  - two ungrounded values on the full file, which the app's check flags under the answer
  - refusals at 81%, not 100%
- **Before the organisation uses it:**
  - run the chat acceptance script ([MAS610_README.md](MAS610_README.md) section 7.5)
  - re-run this evaluation after any conversion for other hardware

Registered as `disk:qwen3-4b-mas610-run3` in `models.json` (MAS610 workspaces only); run2 stays listed for
comparison.

## 8. How to reproduce

```bash
cd ~/Documents/Codex/2026-12-21/or/work
PY=../../.venv-rag/bin/python
$PY -m finetune.build_data                         # data, leakage.md, data_stats.md (~2 min)
$PY -m unittest tests.test_finetune_data           # format, leakage, grounding checks
bash finetune/train.sh                             # LoRA into LLM_FineTuning/adapters/mas610-run3, log + loss curve
$PY -m finetune.evaluate test --adapters run2 run3 # held-out split
$PY -m finetune.evaluate retrieve                  # app evidence once (embedder + Qwen3 8B SQL writer)
$PY -m finetune.evaluate app --adapters run2 run3  # suite scoring on the cached evidence
```

| File | What it is |
| --- | --- |
| `finetune/build_data.py` | Builds the splits, applies leakage control and validation, writes the reports |
| `finetune/sources.py` | Read-only access to taxonomy, reference tables, index chunks, the app's cell lookup and SQL rendering |
| `finetune/families.py` | Families (a)–(e) |
| `finetune/families_kl.py` | Families (f)–(i) and the synthetic variants |
| `finetune/leakage.py` | Near-duplicate measure, evaluation cells, reserved facts |
| `finetune/configs/run3.yaml` | mlx_lm LoRA settings, each justified |
| `finetune/evaluate.py` | Held-out and app-question evaluation, decoded exactly like `generate_mlx` |
| `finetune/reports/` | `leakage.md`, `data_stats.md`, `run3_training.log`, `run3_loss.md/csv`, `run3_eval.md`, raw results |
