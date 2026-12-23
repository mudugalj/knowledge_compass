"""Compare chunking strategies on the files you choose, with questions whose answers you know.

For each strategy the chosen files are chunked and embedded (reusing the cache), every question is
asked, and a passage counts as right when it contains all of that question's `facts` (ignoring case, spacing and markdown). Nothing is saved to a dataset.

    python -m rag_core.chunk_compare data/mas610/notices_announcements data/questions/chunking_mas610.json
    python -m rag_core.chunk_compare <folder> <questions> --files "Notice 610" FAQ --strategies fixed structure

The default is `fixed`. Change it only when another strategy is clearly better: with few questions, a gap
under about 0.1 is noise.
"""

import argparse
import time
from collections.abc import Callable

from .collection import RAGCollection
from .datasets import index_dir
from .ingest import choose_sources
from .local_models import configured
from .suite import load_queries, squash

def scratch_dir():
    """Comparison indexes live apart from your datasets, so they never show up in the library."""
    return index_dir() / "compare"


STRATEGIES = ("fixed", "structure", "hierarchical", "semantic")
CUTS = (1, 3, 5)
NOTES = {"fixed": "Cuts each page into 1,400-character pieces that overlap by 250. Simple, predictable.",
         "structure": "Cuts at headings and paragraph breaks, so a piece is closer to one idea.",
         "hierarchical": "Searches small structured pieces but hands the model their whole section as context.",
         "semantic": "Cuts where neighbouring sentences stop being similar. Smallest pieces and the slowest to build."}
DEFAULT = "fixed"
Progress = Callable[[str, float], None]


def with_metadata(name: str) -> str:
    return name if "+" in name else f"{name}+metadata"


def is_relevant(case: dict, row: dict) -> bool:
    """The passage holds every fact of the question (ignoring case, spacing and markdown)."""
    text = squash(f"{row.get('text', '')} {row.get('parent_text') or ''}")
    return all(squash(fact) in text for fact in case["facts"])


def hit_rank(case: dict, rows: list[dict]) -> int | None:
    """1-based rank of the first passage holding every fact of the question, else None."""
    return next((rank for rank, row in enumerate(rows, 1) if is_relevant(case, row)), None)


def score(cases: list[dict], retrieve) -> dict:
    """Recall@k: share of questions whose answer is in the top k. Precision@k: share of the top k that holds it.

    mrr is the average of 1 / rank of the first right passage (1.0 means it is always first)."""
    ranks, precision = [], {k: [] for k in CUTS}
    for case in cases:
        rows = retrieve(case["query"])
        flags = [is_relevant(case, row) for row in rows]
        ranks.append(flags.index(True) + 1 if True in flags else None)
        for k in CUTS:
            precision[k].append(sum(flags[:k]) / k)
    total = len(cases) or 1
    return {**{f"recall@{k}": sum(r is not None and r <= k for r in ranks) / total for k in CUTS},
            **{f"precision@{k}": sum(values) / total for k, values in precision.items()},
            "mrr": sum(1 / r for r in ranks if r) / total, "questions": len(ranks)}


def compare(sources: list[dict], cases: list[dict], strategies=STRATEGIES, progress: Progress | None = None) -> list[dict]:
    """One result row per strategy: chunk count, average size, recall@1/3/5, precision@1/3/5, mrr, seconds to index."""
    cases = [c for c in cases if c["facts"]]
    if not cases:
        raise ValueError("Add questions with `facts` (text that must appear in the right passage) to compare strategies.")
    say = progress or (lambda message, fraction: None)
    sources = [{k: v for k, v in s.items() if k != "chunking"} for s in sources]  # test each strategy, not the chosen one
    results = []
    for number, strategy in enumerate(strategies):
        say(f"{strategy} · chunking and embedding", number / len(strategies))
        started = time.monotonic()
        collection = RAGCollection(sources, with_metadata(strategy), configured(True), configured(False), cache_dir=scratch_dir())
        collection.index()
        seconds = time.monotonic() - started
        records = [r for _, pipeline in collection.pipelines for r in pipeline.records]
        size = sum(len(r["text"]) for r in records) / max(len(records), 1)
        row = score(cases, lambda query: collection.retrieve(query, max(CUTS)))
        results.append({"strategy": strategy, "chunks": len(records), "avg_chars": round(size), **row,
                        "index_seconds": round(seconds, 1)})
    say("Done", 1.0)
    return results


def best(results: list[dict], margin: float = 0.1) -> str:
    """`fixed` unless another strategy beats it by more than `margin` in recall@3 and is not worse in MRR."""
    base = next((r for r in results if r["strategy"] == DEFAULT), None)
    top = max(results, key=lambda r: (r["recall@3"], r["mrr"]))
    if base and (top["strategy"] == DEFAULT or top["recall@3"] - base["recall@3"] <= margin or top["mrr"] < base["mrr"]):
        return DEFAULT
    return top["strategy"]


def explain(results: list[dict], winner: str) -> str:
    """Why the recommendation is what it is, in one sentence a person can check against the table."""
    by = {r["strategy"]: r for r in results}
    base, top = by.get(DEFAULT), max(results, key=lambda r: (r["recall@3"], r["mrr"]))
    if winner != DEFAULT:
        return (f"{winner} beats {DEFAULT}: right passage in the top 3 for {top['recall@3']:.0%} of questions "
                f"against {base['recall@3']:.0%}, and its rank score is {top['mrr']:.2f} against {base['mrr']:.2f}.")
    if top["strategy"] == DEFAULT or not base:
        return f"{DEFAULT} was the best or tied for best."
    return (f"{top['strategy']} reaches recall@3 {top['recall@3']:.2f} against {base['recall@3']:.2f}, "
            f"but its rank score is {top['mrr']:.2f} against {base['mrr']:.2f}, and the gap is within the noise of "
            f"{top['questions']} questions. Keeping {DEFAULT}.")


def table(results: list[dict]) -> str:
    lines = [f"{'strategy':14}{'chunks':>8}{'chars':>7}{'R@1':>6}{'R@3':>6}{'R@5':>6}{'P@3':>6}{'P@5':>6}{'mrr':>6}{'secs':>7}"]
    for r in results:
        lines.append(f"{r['strategy']:14}{r['chunks']:>8}{r['avg_chars']:>7}{r['recall@1']:>6.2f}{r['recall@3']:>6.2f}"
                     f"{r['recall@5']:>6.2f}{r['precision@3']:>6.2f}{r['precision@5']:>6.2f}{r['mrr']:>6.2f}"
                     f"{r['index_seconds']:>7.1f}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder")
    parser.add_argument("questions")
    parser.add_argument("--files", nargs="*", default=[], help="only files whose label contains one of these")
    parser.add_argument("--strategies", nargs="*", default=list(STRATEGIES))
    args = parser.parse_args()
    sources, _ = choose_sources(args.folder)
    sources = [s for s in sources if s["connector"] in {"pdf_text", "markdown", "powerpoint"}
               and (not args.files or any(f.lower() in s["label"].lower() for f in args.files))]
    print(f"{len(sources)} files: {[s['label'] for s in sources]}")
    results = compare(sources, load_queries(args.questions), args.strategies,
                      progress=lambda message, fraction: print(f"{fraction:4.0%} {message}", flush=True))
    print(table(results))
    print("recommended:", best(results))


if __name__ == "__main__":
    main()
