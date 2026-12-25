# Retrieval experiments

Every retrieval technique in the app is a switch (`rag_core/retrieval/settings.py`). The harness
(`rag_core/experiments.py`) runs one question file through several combinations of switches and reports, for each,
how often the right documents come back and how high they rank. One file per run, named
`<date>-<dataset>-<preset>.md` (readable table) and `.json` (every question, every rank).

```mermaid
flowchart LR
    Q[Question file<br/>data/questions/mas610.json] --> C{Scorable?<br/>expected source is a<br/>chunked document}
    C -- no: SQL tables only,<br/>refusals, no source --> NS[Listed under<br/>Not scored]
    C -- yes --> P[For each combination<br/>in the preset]
    P --> R[One retrieval, k = 8]
    R --> S[recall@1/3/5/8, MRR,<br/>ms per question]
    S --> O[docs/experiments/<br/>date-dataset-preset.md + .json]
```

## Run

From `or/work`, with the RAG environment:

```
python -m rag_core.experiments mas610 data/questions/mas610.json --preset ablation
python -m rag_core.experiments mas610 data/questions/mas610.json --preset weights
python -m rag_core.experiments mas610 data/questions/mas610.json --preset combos
python -m rag_core.experiments mas610 data/questions/mas610.json --preset llm
python -m rag_core.experiments mas610 data/questions/mas610.json --preset combos-llm
python -m rag_core.experiments mas610 data/questions/mas610.json --preset combos --k 1,3,5,10
```

The first three need only the embedding model and take about 10 seconds each on MAS610. `llm` loads the dataset's
answer model (Qwen3 8B locally) and makes one model call per question and combination: 0.6 to 2.2 s per question,
about 3 minutes for the whole preset on 33 questions. `combos-llm` likewise.

## The presets

| Preset | Question it answers | Combinations |
| --- | --- | --- |
| `ablation` | What does each technique contribute? Baseline, then one switch removed (or added) at a time. | baseline · dense only · keywords only · without BM25 · without acronym · without metadata · without diversity · + rerank · + decompose (rules) |
| `weights` | How much should each keyword signal count? One weight moved up or down from the default. | baseline · BM25 0.2 / 0.6 (default 0.35) · acronym 0.4 / 1.2 (default 0.75) · metadata 0.4 / 1.2 (default 0.8) |
| `combos` | Do the single-switch wins add up? Combinations suggested by the ablation. | baseline · dense + metadata · dense + metadata + acronym · dense + metadata + BM25 0.2 + acronym 0.4 · dense only · baseline without diversity |
| `llm` | Do model-written queries find what the user's own words miss? Each adds a query to the plain search. | baseline · + rewrite (keywords) · + rewrite (HyDE) · + decompose (model) |
| `combos-llm` | Does HyDE add anything on top of the best keyword-free combination? Uses the model. | dense + metadata · dense + metadata + HyDE |

The baseline is always the app's behaviour today: `dense + 0.35·BM25 + 0.75·acronym + 0.8·metadata`, diversity on,
no reranker, no rewrite, no decomposition.

## How to read the numbers

- **recall@k**: share of scored questions whose expected sources are *all* in the top k passages. recall@1 is "the
  first passage is right"; recall@5 is roughly "the model will see it" (the app hands about 5 to 8 passages to the
  model).
- **MRR** (mean reciprocal rank): average of 1 / rank of the first expected source. 1.0 = always first; 0.5 = on
  average second. It rewards ranking, where recall@5 rewards coverage.
- **ms / question**: retrieval time only (plus the model call for `llm`).
- **missed at 5** and **gained / lost**: the question ids behind the numbers. Read these before trusting a delta:
  a +0.06 that is two questions you can explain is worth more than a +0.06 you cannot.
- **Not scored**: questions answered from database tables by SQL (never chunked), questions that should be refused,
  and questions without an expected source. Retrieval scores say nothing about them; the full suite
  (`python -m rag_core.suite_run`) covers answers.

**Noise.** MAS610 has 33 scored questions, so **one question moves recall by 0.03**. A difference of 0.03 is one
question and is noise; 0.06 (two questions) is a hint; treat only larger, consistent differences as findings.

## Best combinations so far (MAS610, 33 scored questions, 2026-12-25)

| Combination | recall@1 | recall@3 | recall@5 | recall@8 | MRR | ms | Run |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline (today's default) | 0.758 | 0.879 | 0.909 | 0.970 | 0.831 | 44 | all |
| **dense + metadata** (BM25 0, acronym 0) | 0.727 | 0.879 | **1.000** | **1.000** | 0.820 | 41 | combos |
| dense + metadata + acronym (BM25 0) | 0.727 | 0.879 | 0.970 | 0.970 | 0.816 | 38 | combos, ablation |
| dense + metadata + BM25 0.2 + acronym 0.4 | 0.697 | **0.909** | 0.970 | 1.000 | 0.809 | 38 | combos |
| baseline with BM25 0.2 | 0.697 | 0.909 | 0.970 | 0.970 | 0.805 | 37 | weights |
| baseline with acronym 0.4 | 0.758 | 0.879 | 0.909 | 1.000 | **0.835** | 38 | weights |
| dense only | 0.606 | 0.818 | 0.970 | 1.000 | 0.733 | 38 | ablation, combos |
| without metadata | 0.515 | 0.818 | 0.909 | 0.970 | 0.683 | 40 | ablation |
| + rerank (bge-reranker-base) | 0.758 | 0.758 | 0.909 | 0.909 | 0.788 | 1498 | ablation |
| + rewrite (HyDE, Qwen3 8B) | 0.758 | 0.879 | 0.939 | 0.970 | 0.830 | 1304 | llm |
| + rewrite (keywords, Qwen3 8B) | 0.545 | 0.879 | 0.909 | 0.939 | 0.703 | 2224 | llm |
| + decompose (model, Qwen3 8B) | 0.758 | 0.879 | 0.909 | 0.970 | 0.830 | 580 | llm |
| dense + metadata + rewrite (HyDE) | 0.758 | 0.848 | 0.970 | 1.000 | 0.828 | 1308 | combos-llm |

What the table says, with the caveat that every difference here is one to three questions:

- **Metadata is the signal that matters most.** Removing it costs 8 questions at rank 1 (0.758 → 0.515).
- **Dense + metadata finds every scored question within 5** (the only combination to do so), at the cost of one
  question at rank 1 (0.758 → 0.727) and 0.011 MRR. The three questions it gains (mas610-09, -19, -38) are all ones
  where BM25 or acronym match pushed a wrong but word-similar passage up. It is not a free win: it reorders 13 of
  33 questions, and five questions with codes in them (B1, B2, "FAQ (3 Dec 2024)") fall from rank 1 to rank 2–5.
  See the learning log, section 10.
- Softening the keyword weights (BM25 0.2, acronym 0.4) is in between: better recall@3 and @5 than the baseline,
  slightly worse rank 1.
- Model-written queries do not pay for their cost: HyDE gains one question net (+0.03, noise) for 1.3 s per
  question and adds nothing on top of dense + metadata; the keyword rewrite costs 7 questions at rank 1; model
  decomposition almost always returns the question unchanged on this set.
- The reranker and rule-based decomposition do not help on this set.

Recommendation and evidence: `docs/RAG_LEARNING_LOG.md`, section 10. Defaults are not changed until the manager
decides.
