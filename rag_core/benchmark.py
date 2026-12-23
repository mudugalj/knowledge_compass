"""Measure retrieval on the reference questions you already saved under Evaluation.

    python -m rag_core.benchmark "My dataset" --k 5

Reports recall@k (share of expected locations found) and MRR (rank of the first hit).
Run it before and after changing chunking, embeddings or fusion weights.
"""

import argparse
import json

from .evaluation import dataset_scope, evidence_key, references


def score_case(retrieved: list[str], expected: list[str]) -> dict:
    """`retrieved` is an ordered list of evidence keys. Expected locations are matched exactly."""
    wanted = set(expected)
    hits = [i for i, key in enumerate(retrieved, 1) if key in wanted]
    found = {key for key in retrieved if key in wanted}
    return {"recall": len(found) / len(wanted) if wanted else None,
            "rr": 1 / hits[0] if hits else 0.0}


def run(retrieve, cases: list[dict], k: int = 5) -> dict:
    """`retrieve(question, k)` returns evidence rows. Cases without expected locations are skipped."""
    rows = []
    for case in cases:
        if not case.get("expected"):
            continue
        keys = list(dict.fromkeys(evidence_key(r) for r in retrieve(case["question"], k)))
        rows.append({"question": case["question"], **score_case(keys, case["expected"])})
    n = len(rows)
    return {"k": k, "questions": n,
            "recall_at_k": round(sum(r["recall"] for r in rows) / n, 3) if n else None,
            "mrr": round(sum(r["rr"] for r in rows) / n, 3) if n else None,
            "misses": [r["question"] for r in rows if r["rr"] == 0]}


def main():
    from .datasets import saved_datasets
    from .ingest import open_collection
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset")
    parser.add_argument("--k", type=int, default=5)
    args = parser.parse_args()
    ds = saved_datasets()[args.dataset]
    collection = open_collection(args.dataset)
    cases = list(references(dataset_scope(ds)).values())
    print(json.dumps(run(lambda q, k: collection.retrieve(q, k), cases, args.k), indent=2))


if __name__ == "__main__":
    main()
