# Retrieval experiment: mas610 · combos-llm

2026-12-25 · questions: `data/questions/mas610.json` · scored: 33 · one retrieval at k = 8 per question and combination.

| Combination | recall@1 | recall@3 | recall@5 | recall@8 | MRR | ms / question | missed at 5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| dense + metadata | 0.727 | 0.879 | 1.000 | 1.000 | 0.820 | 46 | - |
| dense + metadata + rewrite (HyDE) | 0.758 (+0.031) | 0.848 (-0.031) | 0.970 (-0.030) | 1.000 (+0.000) | 0.828 (+0.008) | 1308 | mas610-13 |

## Questions that change against the baseline (found within 5)

- **dense + metadata + rewrite (HyDE)**: gained none · lost mas610-13

## Not scored

- mas610-20: database tables only
- mas610-21: database tables only
- mas610-23: database tables only
- mas610-24: database tables only
- mas610-26: database tables only
- mas610-27: database tables only
- mas610-29: database tables only
- mas610-32: no expected source
- mas610-39: no expected source
- mas610-40: no expected source
- mas610-41: no expected source
- mas610-42: no expected source
- mas610-43: no expected source
- mas610-44: no expected source
- mas610-45: no expected source
- mas610-46: no expected source
- mas610-55: should be refused
- mas610-56: should be refused
- mas610-57: no expected source
- mas610-58: should be refused
- mas610-59: should be refused
- mas610-60: should be refused
- mas610-61: no expected source
- mas610-62: no expected source
- mas610-63: no expected source
- mas610-64: no expected source
- mas610-65: no expected source
- mas610-66: no expected source
- mas610-67: no expected source

Notes: recall@k = share of questions whose expected sources are all in the top k. MRR = average of 1 / rank of the first expected source. With this many questions one question moves recall by 0.030; smaller differences are noise.
