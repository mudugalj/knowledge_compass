# Retrieval experiment: acme · generality

2026-12-25 · questions: `data/questions/acme.json` · scored: 10 · one retrieval at k = 8 per question and combination.

| Combination | recall@1 | recall@3 | recall@5 | recall@8 | MRR | ms / question | missed at 5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| before | 0.300 | 0.500 | 0.900 | 1.000 | 0.665 | 36 | acme-02 |
| + rarity-weighted acronyms | 0.300 (+0.000) | 0.500 (+0.000) | 0.800 (-0.100) | 1.000 (+0.000) | 0.660 (-0.005) | 14 | acme-02, acme-05 |
| + dataset-wide BM25 | 0.300 (+0.000) | 0.500 (+0.000) | 0.900 (+0.000) | 1.000 (+0.000) | 0.665 (+0.000) | 14 | acme-02 |
| BM25 off | 0.300 (+0.000) | 0.500 (+0.000) | 0.900 (+0.000) | 0.900 (-0.100) | 0.665 (+0.000) | 14 | acme-02 |

## Questions that change against the baseline (found within 5)

- **+ rarity-weighted acronyms**: gained none · lost acme-05
- **+ dataset-wide BM25**: gained none · lost none
- **BM25 off**: gained none · lost none

## Not scored

- acme-13: database tables only
- acme-14: database tables only
- acme-15: database tables only
- acme-16: database tables only
- acme-17: database tables only
- acme-11: should be refused
- acme-12: should be refused

Notes: recall@k = share of questions whose expected sources are all in the top k. MRR = average of 1 / rank of the first expected source. With this many questions one question moves recall by 0.100; smaller differences are noise.
