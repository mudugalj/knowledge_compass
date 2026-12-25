# Rarity weighting, synonyms and BM25: what was wrong, what we changed, what it did

Written for: anyone who reads or reviews how the MAS610 assistant finds its evidence, with or without a search
background. Every number here comes from the MAS610 index (974 passages) and the experiment reports in
[docs/experiments/](experiments/), all run on 25 Dec 2026.

---

## 1. In one minute

| | Before | After (MAS610 profile) |
| --- | --- | --- |
| Questions whose source is in the top 5 | 30 of 33 (0.909) | **33 of 33 (1.000)** |
| Source ranked first | 25 of 33 (0.758) | 23 of 33 (0.697) |
| Missed questions | 09 (Banking Act), 19, 38 | none |

Three changes, all measured one at a time:

1. **Rarity-weighted acronyms.** An acronym in the question now counts according to how rare it is. "MAS" is in
   442 of 974 passages, so it counts about an eighth as much as before.
2. **Synonyms.** "MAS", "the Authority" and "Monetary Authority of Singapore" count as the same thing. The Banking
   Act says "the Authority" 526 times and "MAS" never.
3. **BM25 off for MAS610 only.** On MAS610's repetitive wording, BM25 lifted the wrong passages. On Biochem it still
   helps, so it stays on everywhere else.

Two other fixes were tested and **not** adopted, with the reasons in section 6.

---

## 2. How a passage is scored

Every passage gets one score; the highest scores become the evidence the model sees.

```mermaid
flowchart LR
    Q(["Question"]) --> D["Dense similarity<br/>meaning, 0 to 1<br/>weight 1"]
    Q --> B["BM25 word match<br/>shared words, rare words count more<br/>weight 0.35 (MAS610: 0)"]
    Q --> A["Acronym match<br/>upper-case codes such as MAS, SSIC<br/>weight 0.75"]
    Q --> M["Metadata match<br/>document type, period<br/>weight 0.8"]
    D --> S(("Score"))
    B --> S
    A --> S
    M --> S
    S --> E(["Top passages → evidence"])
```

`score = dense + 0.35 × BM25 + 0.75 × acronym + 0.8 × metadata`

---

## 3. What "rarity" means

A word that appears in almost every passage cannot tell passages apart. A word in only a few points straight at
them. Search engines measure this with **IDF** (inverse document frequency): the fewer passages contain a word, the
higher its weight. We scale it to 0–1 and call it **rarity**.

Real numbers from the MAS610 index (974 passages):

| Term | Passages containing it | Rarity (0–1) | What it means |
| --- | --- | --- | --- |
| `deadline` | 2 | **0.92** | Points straight at the answer |
| `nbfi` | 10 | 0.70 | Very specific |
| `valuation` | 10 | 0.70 | Very specific |
| `ssic` | 23 | 0.58 | Specific |
| `classification` | 51 | 0.45 | Fairly common |
| `mas` | 442 | **0.12** | Almost no signal: nearly half of all passages |
| `report` | 486 | 0.11 | No signal |

"MAS" is in 442 passages, not just the ones that mention it in their text: every passage also carries a hidden
title prefix for search, and the FAQ, Guidelines and Notice titles all contain "MAS". The Banking Act's title
does not.

---

## 4. Example 1: question 09, the "MAS" problem

> *What does the Banking Act say about the powers of MAS to require information from banks?*
> The answer is in the Banking Act.

### Before: the Banking Act is not even in the top 8

| Rank | Passage | Score | Dense | BM25 | Acronym |
| --- | --- | --- | --- | --- | --- |
| 1 | MAS Notice 610, page 1 | 1.602 | 0.632 | 0.627 | **1.000** |
| 2 | FAQ, line 278 | 1.540 | 0.565 | 0.643 | **1.000** |
| 3 | FAQ, line 2046 | 1.467 | 0.528 | 0.542 | **1.000** |
| … | (Banking Act passages score about 1.09; the 5th FAQ passage scores 1.459) | | | | |

Every FAQ and Notice passage contains "MAS", so each gets the **full acronym bonus**, 0.75 × 1.000 = **+0.75**. The
Banking Act passages say "the Authority", so they get nothing. That single bonus decides the ranking.

### Fix A, rarity weighting: the Banking Act moves to ranks 1–4

| Rank | Passage | Score | Dense | BM25 | Acronym |
| --- | --- | --- | --- | --- | --- |
| 1 ✓ | Banking Act, page 108 | 1.092 | 0.623 | 0.654 | 0.000 |
| 2 ✓ | Banking Act, page 153 | 1.088 | 0.649 | 0.568 | 0.000 |
| 3 ✓ | Banking Act, page 98 | 1.076 | 0.639 | 0.565 | 0.000 |
| 4 ✓ | Banking Act, page 8 | 1.074 | 0.593 | 0.686 | 0.000 |
| 5 | MAS Notice 610, page 1 | 0.943 | 0.632 | 0.627 | **0.122** |

The arithmetic for the Notice passage:

| | Before | With rarity |
| --- | --- | --- |
| "MAS" found in the passage | yes | yes |
| Weight of "MAS" | 1.00 (every acronym counted fully) | **0.12** (it is in 442 of 974 passages) |
| Acronym bonus, × 0.75 | **+0.75** | **+0.09** |

The bonus did not disappear; it shrank to what "MAS" is worth as evidence. Now meaning (dense) and the document
type ("legislation", from the metadata match) decide, and both favour the Banking Act.

### Fix B, synonyms: the Banking Act matches "MAS" too

With the group `MAS = the Authority = Monetary Authority of Singapore`, the Banking Act passages now also get the
acronym bonus (1.000), and they rank 1–4 again, with scores around 1.85. This fixes question 09 a second way: by
making the match fair rather than making it smaller.

### Both together

Rank 1–4 are Banking Act passages, and the "MAS" bonus is small for everyone (0.122). This is the most robust form:
the Banking Act matches through the synonym, and no passage wins just for saying "MAS".

### Rarity weighting vs synonyms vs BM25

| | Rarity weighting | Synonyms | BM25 |
| --- | --- | --- | --- |
| Changes | **How much** an acronym match counts | **What** counts as a match | Scores shared words |
| Source | Calculated from the data | Written and reviewed by people | Calculated from the data |
| On question 09 | Shrinks the unfair +0.75 to +0.09 | Lets "the Authority" match "MAS" | Did not help: both sides share words like "banks", "powers" |
| Related to BM25? | Yes: it is BM25's rarity ingredient (IDF), applied to acronyms | No | — |

---

## 5. Example 2: question 38, why BM25 judged "rare" per file

> *How should valuation or classification of an item be handled, according to the Guidelines?*

BM25 was computed **inside each file separately**. So "how rare is *classification*?" got a different answer in
each file:

| Where rarity is judged | Passages with "classification" | Rarity weight (IDF) |
| --- | --- | --- |
| Inside the Guidelines file | 24 of 81 | **1.21** (common here) |
| Inside the FAQ file | 25 of 343 | **2.60** (rare here) |
| Over the whole dataset | 51 of 974 | 2.94 (the same for everyone) |

Per file, the same word counted more than twice as much in an FAQ passage as in a Guidelines passage. FAQ passages
took the top 5 and the right Guidelines passage sat at **rank 6**. With rarity judged over the whole dataset, it
moves to **rank 2**. With BM25 off altogether, it is also rank 2, because dense similarity alone finds it.

---

## 6. What we tried and did not adopt

| Change | Result on MAS610 | Decision | Why |
| --- | --- | --- | --- |
| **Codes kept whole** (B2_2_I as one token, not b2 / 2 / i) | recall@1 0.758 → 0.667; recall@5 unchanged; twice as slow | **Not adopted** | Whole codes are rare and precise (B2_2_I: rarity 0.87), but questions mostly write "B2" or "Annex 2 Part I" while passages write "B2_2_I", so whole tokens stop matching. Codes are better served by the exact cell lookup and the knowledge-layer `find_cell`. |
| **Dataset-wide BM25 rarity** | finds 19 and 38 (recall@5 0.970), but recall@1 0.758 → 0.606 | **Not adopted for MAS610**; kept as an option | It fixes the per-file flaw, but makes BM25 count for more overall, and on MAS610's repetitive wording that pushes wrong passages to rank 1. Neutral on Biochem and acme. |

---

## 7. All results

MAS610, 33 scored questions (one question = 0.03). Reports:
[bm25-fixes](experiments/2026-12-25-mas610-bm25-fixes.md), [bm25-fixes-2](experiments/2026-12-25-mas610-bm25-fixes-2.md).

| Combination | recall@1 | recall@3 | recall@5 | recall@8 | MRR | Missed at 5 |
| --- | --- | --- | --- | --- | --- | --- |
| Before (BM25 0.35, no fixes) | 0.758 | 0.879 | 0.909 | 0.970 | 0.831 | 09, 19, 38 |
| + rarity-weighted acronyms | **0.788** | 0.909 | 0.939 | 1.000 | **0.861** | 19, 38 |
| + synonyms | **0.788** | 0.909 | 0.939 | 1.000 | **0.861** | 19, 38 |
| + codes kept whole | 0.667 | 0.909 | 0.909 | 0.970 | 0.773 | 09, 19, 38 |
| + dataset-wide BM25 rarity | 0.606 | 0.909 | 0.970 | 0.970 | 0.763 | 09 |
| BM25 off, no fixes | 0.727 | 0.879 | 0.970 | 0.970 | 0.816 | 09 |
| **Rarity + synonyms, BM25 off (chosen)** | 0.697 | 0.879 | **1.000** | **1.000** | 0.802 | **none** |
| Rarity + synonyms, BM25 0.2 | 0.667 | **0.939** | **1.000** | **1.000** | 0.795 | none |
| All four fixes | 0.515 | 0.879 | 0.970 | 1.000 | 0.692 | 54 |

```mermaid
xychart-beta
    title "MAS610: questions found within the top 5 (of 33)"
    x-axis ["Before", "+ rarity", "+ synonyms", "BM25 off", "Chosen"]
    y-axis "Questions" 25 --> 33
    bar [30, 31, 31, 32, 33]
```

### The choice, and its cost

Two good options:

- **Rarity + synonyms, BM25 kept:** the best rank-1 (0.788) and MRR (0.861), but questions 19 and 38 miss the top 5.
- **Rarity + synonyms, BM25 off (chosen):** every question within the top 5; rank 1 drops from 25 to 23 questions.

The app hands the answer model 6–8 passages, so a source in the top 5 is used either way; a source outside it is
never seen. We chose the option with no misses. The rank-1 cost is two questions.

### Other datasets: defaults unchanged

| Dataset | Rarity weighting | BM25 off |
| --- | --- | --- |
| Biochem (26 questions) | no change | **worse**: recall@1 0.808 → 0.692 |
| acme (10 questions) | one question fewer in the top 5 | no change at 5 |

So the fixes live in a **MAS610 profile**, not in the global defaults. Each dataset can have its own.

---

## 8. Where it lives and how to repeat it

| What | Where |
| --- | --- |
| The MAS610 profile (settings and synonym groups) | [retrieval_profiles.json](../retrieval_profiles.json) |
| The switches and their defaults | [rag_core/retrieval/settings.py](../rag_core/retrieval/settings.py) (`acronym_idf`, `synonyms`, `keep_codes`, `bm25_scope`) |
| Rarity, tokenizer, synonyms | [rag_core/retrieval/corpus.py](../rag_core/retrieval/corpus.py) |
| Scoring | [rag_core/retrieval/\_\_init\_\_.py](../rag_core/retrieval/__init__.py) `hybrid_search` |
| Tests | [tests/test_rarity.py](../tests/test_rarity.py) |

```bash
# all combinations, with recall@k and MRR
python -m rag_core.experiments mas610 data/questions/mas610.json --preset bm25-fixes
# the score parts of every top passage for one question (how the tables in section 4 were made)
python -m rag_core.experiments mas610 data/questions/mas610.json --preset bm25-fixes --explain mas610-09
```

In the app, the live trace shows a `retrieval.settings` step saying which settings applied and whether they came
from the dataset profile or were chosen for that run.

**Adding a synonym:** add a group to `synonyms` in `retrieval_profiles.json`, rerun the preset, and keep it only if
no question is lost. Synonyms are written by people, so a regulatory reviewer should confirm each group. A wrong
synonym makes unrelated passages match.

---

## 9. Caveats

- 33 scored questions: one question moves recall by 0.03. The chosen profile differs from the next best by one or
  two questions; the clearest win is question 09, which two independent fixes solve.
- Questions answered only from database tables are not scored here (they never depend on passage ranking).
- For a synonym group, "passages containing it" uses the largest single term's count, not the exact union, so the
  rarity of a group is slightly overstated.
