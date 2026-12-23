"""Run a question file against a folder of documents: ingest, retrieve, answer, score, report.

    python -m rag_core.suite_run data/acme data/questions/acme.json
    python -m rag_core.suite_run data/mas610 data/questions/mas610.json --no-answer --report reports/mas610.md

The dataset is built on first use and reused afterwards. `--no-answer` scores retrieval only (fast, no model).
"""

import argparse
import sys
from pathlib import Path

from .ingest import ingest, open_collection
from .suite import evaluate, load_queries, markdown_report, summary

DEFAULT_LIMIT = 6


def run(folder: str, questions: str, *, name: str | None = None, answers: bool = True, limit: int = DEFAULT_LIMIT,
        report: str | None = None, only: str | None = None, out=sys.stdout) -> list[dict]:
    name = name or Path(folder).resolve().name
    built = ingest(folder, name, progress=lambda message, fraction: print(f"\r{fraction:4.0%} {message[:70]:70}", end="", file=out))
    print(f"\n{name}: {len(built.files)} files, {built.chunks:,} chunks. "
          f"{len(built.problems)} need attention: {[f.label for f in built.problems][:5]}", file=out)
    collection = open_collection(name)
    cases = [c for c in load_queries(questions) if not only or only in c["id"] or only in c["tags"]]
    results = evaluate(
        cases, lambda query: collection.retrieve(query, limit),
        (lambda query, rows: collection.answer(query, rows, include_images=False)["answer"]) if answers else None)
    for r in results:
        flags = f"source={r['source_found']} answer={r['answer_ok']}"
        print(f"[{r['id']}] {flags}  {r['query'][:70]}", file=out)
    print("SUMMARY", summary(results), file=out)
    if report:
        Path(report).parent.mkdir(parents=True, exist_ok=True)
        Path(report).write_text(markdown_report(f"{name} · {Path(questions).name}", results), encoding="utf-8")
        print("report written to", report, file=out)
    return results


def run_saved(name: str, questions: str, *, answers: bool = False, limit: int = DEFAULT_LIMIT, progress=None) -> list[dict]:
    """Score a question file against a dataset that is already built. `progress(done, total)` is called per question."""
    collection = open_collection(name)
    cases = load_queries(questions)
    count = []

    def retrieve(query):
        count.append(1)
        progress and progress(len(count), len(cases))
        return collection.retrieve(query, limit)
    return evaluate(
        cases, retrieve,
        (lambda query, rows: collection.answer(query, rows, include_images=False)["answer"]) if answers else None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder")
    parser.add_argument("questions")
    parser.add_argument("--name")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--no-answer", action="store_true")
    parser.add_argument("--only", help="run questions whose id or tag contains this text")
    parser.add_argument("--report")
    args = parser.parse_args()
    run(args.folder, args.questions, name=args.name, answers=not args.no_answer, limit=args.limit,
        report=args.report, only=args.only)


if __name__ == "__main__":
    main()
