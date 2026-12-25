# Retrieval experiment: biochem · generality

2026-12-25 · questions: `data/questions/biochem.json` · scored: 26 · one retrieval at k = 8 per question and combination.

| Combination | recall@1 | recall@3 | recall@5 | recall@8 | MRR | ms / question | missed at 5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| before | 0.808 | 1.000 | 1.000 | 1.000 | 0.904 | 28 | - |
| + rarity-weighted acronyms | 0.808 (+0.000) | 1.000 (+0.000) | 1.000 (+0.000) | 1.000 (+0.000) | 0.904 (+0.000) | 19 | - |
| + dataset-wide BM25 | 0.808 (+0.000) | 1.000 (+0.000) | 1.000 (+0.000) | 1.000 (+0.000) | 0.904 (+0.000) | 18 | - |
| BM25 off | 0.692 (-0.116) | 1.000 (+0.000) | 1.000 (+0.000) | 1.000 (+0.000) | 0.846 (-0.058) | 19 | - |

## Questions that change against the baseline (found within 5)

- **+ rarity-weighted acronyms**: gained none · lost none
- **+ dataset-wide BM25**: gained none · lost none
- **BM25 off**: gained none · lost none

## Not scored

- biochem-n1: should be refused
- biochem-n2: should be refused

Notes: recall@k = share of questions whose expected sources are all in the top k. MRR = average of 1 / rank of the first expected source. With this many questions one question moves recall by 0.038; smaller differences are noise.
