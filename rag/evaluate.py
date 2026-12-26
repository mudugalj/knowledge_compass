"""Measure a project with questions whose answers you know. Change one thing, run again, keep what improves the numbers.

    python -m rag.evaluate mas610 data/questions/mas610.json                       # were the right sources found?
    python -m rag.evaluate mas610 data/questions/mas610.json --answers             # and are the answers right?
    python -m rag.evaluate mas610 data/questions/mas610.json --set lexical=0       # try a retrieval setting
    python -m rag.evaluate mas610 data/questions/chunking_mas610.json --compare-chunking --files FAQ

Question file (JSON); every field of expected_output is optional:
    {"queries": [{"id": "q1", "query": "...", "tags": ["revenue"],
                  "expected_output": {"answer": "...", "facts": ["18.3%"], "negative": false,
                                      "sources": [{"document": "a.pdf", "pages": [3, 4]},
                                                  {"any_of": ["x.csv", "y.csv"]}]}}]}
"""

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import time

from .answer import ungrounded
from .chunking import DEFAULT_STRATEGY, STRATEGIES
from .collection import Collection
from .config import index_dir, load_env
from .datasets import find, open_project
from .readers import SQL
from .retrieval import Settings, for_scope, using


FILLER = {"a", "an", "and", "are", "as", "be", "by", "for", "in", "is", "it", "of", "on", "or", "the", "to", "under", "with"}
ANSWER_SHARE = 0.8
ABSTAIN_WORDS = ("insufficient evidence", "not specified", "does not", "no evidence", "cannot", "not provided", "not in",
                 "not mentioned", "no information", "unable to find")


def load_queries(path) -> list[dict]:
    items = json.loads(Path(path).read_text(encoding="utf-8"))["queries"]
    cases = []
    for q in items:
        expected = q.get("expected_output", {})
        cases.append({"id": q["id"], "query": q["query"], "tags": q.get("tags", []),
                      "answer": expected.get("answer", ""), "facts": expected.get("facts", []),
                      "negative": expected.get("negative", False), "sources": expected.get("sources", [])})
    return cases


def words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9_]+", text.casefold()) if w not in FILLER]


def squash(text: str) -> str:
    """Lower-case and drop spacing, commas and markdown so `**1,529 k**` matches `1529k`."""
    return re.sub(r"[\s*_`,]+", "", text.casefold())


def answer_ok(expected: str, actual: str) -> bool:
    """True when at least 80% of the expected content words appear in the answer. Order is ignored."""
    wanted = set(words(expected))
    return bool(wanted) and len(wanted & set(words(actual))) / len(wanted) >= ANSWER_SHARE


def facts_ok(facts: list[str], actual: str) -> bool:
    """Every required fact appears verbatim (ignoring case, spacing and markdown)."""
    flat = squash(actual)
    return bool(facts) and all(squash(fact) in flat for fact in facts)


def abstained(actual: str) -> bool:
    return any(phrase in actual.casefold() for phrase in ABSTAIN_WORDS)


def _names(row: dict) -> set[str]:
    names = set()
    for label in str(row.get("source_file", "")).split("::")[0].split(" + "):  # a joined SQL answer names every file
        workbook = label.split(" · ")[0]  # "book.xlsx · Sheet" is one tab of book.xlsx
        names |= {PurePosixPath(workbook).name, workbook.removesuffix(" (rows)"), PurePosixPath(workbook.removesuffix(" (rows)")).name}
    # A SQL result names the files behind the tables it read.
    names |= {PurePosixPath(str(f)).name for f in (row.get("metadata") or {}).get("files", [])}
    return names | {PurePosixPath(str(row.get("source", ""))).name}


def _row_page(row: dict) -> int | None:
    found = re.search(r"page=(\d+)", str(row.get("location", "")))
    return row.get("page") or (int(found[1]) if found else None)


def source_ok(expected: dict, evidence: list[dict]) -> bool:
    """The expected document appears in the evidence, on one of the expected pages when pages are given."""
    wanted = set(expected.get("any_of") or [expected.get("document")])
    pages = set(expected.get("pages") or ([expected["page_number"]] if "page_number" in expected else []))
    for row in evidence:
        if not wanted & _names(row):
            continue
        if not pages or _row_page(row) in pages:
            return True
    return False


def evaluate(cases: list[dict], retrieve, answer=None) -> list[dict]:
    """`retrieve(query)` -> evidence rows. `answer(query, rows)` -> text, optional."""
    results = []
    for case in cases:
        try:
            rows, error = retrieve(case["query"]), ""
        except Exception as exc:  # record it and keep going, so one bad question cannot stop a run
            rows, error = [], f"{type(exc).__name__}: {exc}"
        found = all(source_ok(s, rows) for s in case["sources"]) if case["sources"] else None
        text = answer(case["query"], rows) if answer and rows else ""
        if case["negative"]:
            correct = abstained(text) if answer else None
        elif case["facts"]:
            correct = facts_ok(case["facts"], text) if answer else None
        elif case["answer"]:
            correct = answer_ok(case["answer"], text) if answer else None
        else:
            correct = None
        results.append({"id": case["id"], "query": case["query"], "tags": case["tags"],
                        "expected": case["answer"] or ", ".join(case["facts"]), "answer": text, "error": error,
                        "source_found": found, "answer_ok": correct,
                        "ungrounded": ungrounded(text, rows, case["query"]) if text else [],
                        "top_sources": [f"{r.get('source_file')} {r.get('location', '').split('::')[-1]}" for r in rows[:3]]})
    return results


def summary(results: list[dict]) -> dict[str, str]:
    def rate(key):
        scored = [r[key] for r in results if r[key] is not None]
        return f"{sum(scored)}/{len(scored)}" if scored else "n/a"
    return {"source_found": rate("source_found"), "answer_ok": rate("answer_ok")}


def markdown_report(title: str, results: list[dict]) -> str:
    """A table a person can scan: one row per question, with the answer trimmed."""
    mark = {True: "pass", False: "FAIL", None: "-"}
    lines = [f"# {title}", "", f"Sources found {summary(results)['source_found']} · answers correct {summary(results)['answer_ok']}", "",
             "| id | question | source | answer | top evidence |", "| --- | --- | --- | --- | --- |"]
    for r in results:
        short = (r["answer"] or r["error"]).replace("\n", " ").replace("|", "/")[:110]
        lines.append(f"| {r['id']} | {r['query'][:70]} | {mark[r['source_found']]} | {mark[r['answer_ok']]} | "
                     f"{'; '.join(r['top_sources'][:2])[:80]} |")
        lines.append(f"| | _{short}_ | | | |")
    return "\n".join(lines) + "\n"


# ---- chunking strategies side by side --------------------------------------------------------------------------------


CUTS = (1, 3, 5)


def is_relevant(case: dict, row: dict) -> bool:
    """The passage holds every fact of the question (ignoring case, spacing and markdown)."""
    text = squash(f"{row.get('text', '')} {row.get('parent_text') or ''}")
    return all(squash(fact) in text for fact in case["facts"])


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


def compare_chunking(sources: list[dict], cases: list[dict], strategies=STRATEGIES) -> list[dict]:
    """Index the documents with each strategy (apart from your datasets) and score the same questions."""
    cases = [c for c in cases if c["facts"]]
    if not cases or not sources:
        raise ValueError("Comparing needs documents, and questions with `facts` (text the right passage must contain).")
    results = []
    for strategy in strategies:
        started = time.monotonic()
        plain = [{k: v for k, v in s.items() if k != "chunking"} for s in sources]
        collection = Collection(plain, strategy=f"{strategy}+metadata", folder=index_dir() / "compare")
        for _, index in collection.indexes:
            index.build()
        seconds = time.monotonic() - started
        records = [r for _, index in collection.indexes for r in index.records]
        results.append({"strategy": strategy, "chunks": len(records),
                        **score(cases, lambda query: collection.retrieve(query, max(CUTS))), "seconds": round(seconds, 1)})
    return results


def best(results: list[dict], margin: float = 0.1) -> str:
    """The default unless another strategy clearly beats it: with few questions, a small gap is noise."""
    default = DEFAULT_STRATEGY.split("+")[0]
    base = next((r for r in results if r["strategy"] == default), None)
    top = max(results, key=lambda r: (r["recall@3"], r["mrr"]))
    if base and (top["recall@3"] - base["recall@3"] <= margin or top["mrr"] < base["mrr"]):
        return default
    return top["strategy"]


# ---- command line -------------------------------------------------------------------------------------------------
def parse_settings(pairs: list[str], base: Settings) -> Settings:
    """["lexical=0", "synonyms=true"] on top of the project's own settings."""
    values = base.as_dict()
    for pair in pairs:
        key, _, text = pair.partition("=")
        if key not in values:
            raise ValueError(f"Unknown setting {key!r}. Choose from: {', '.join(values)}.")
        kind = type(values[key])
        values[key] = text.lower() in ("true", "1", "yes", "on") if kind is bool else kind(text)
    return Settings(**values)


def main() -> None:
    try:
        _main()
    except (OSError, ValueError) as exc:  # a wrong name or setting: say so, without a stack trace
        raise SystemExit(f"error: {exc}") from None


def _main() -> None:
    parser = argparse.ArgumentParser(description="Score a project with questions whose answers you know.")
    parser.add_argument("project", help="a dataset or workspace that is already built")
    parser.add_argument("questions", help="a question file, e.g. data/questions/mas610.json")
    parser.add_argument("--answers", action="store_true", help="also generate and check the answers (slower)")
    parser.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE", help="retrieval settings for this run")
    parser.add_argument("--only", help="questions whose id or tag contains this text")
    parser.add_argument("--limit", type=int, default=6, help="passages per question")
    parser.add_argument("--report", help="write the results to this Markdown file")
    parser.add_argument("--compare-chunking", action="store_true", help="compare the chunking strategies instead")
    parser.add_argument("--files", nargs="*", default=[], help="with --compare-chunking: file names to include")
    args = parser.parse_args()
    load_env()
    cases = [c for c in load_queries(args.questions) if not args.only or args.only in c["id"] or args.only in c["tags"]]
    if args.compare_chunking:
        found = find(args.project)
        sources = [s for s in (found.sources() if found else []) if s["connector"] not in (SQL, "table_text")
                   and (not args.files or any(f.lower() in s["label"].lower() for f in args.files))]
        results = compare_chunking(sources, cases)
        for r in results:
            print("  ".join(f"{k} {v:.2f}" if isinstance(v, float) else f"{k} {v}" for k, v in r.items()))
        print("recommended:", best(results))
        return
    collection = open_project(args.project)
    collection.require_ready()
    settings = parse_settings(args.set, for_scope(*collection.scope_names()))
    print(f"{args.project}: {len(cases)} questions · retrieval: {settings.label()}")
    with using(settings):
        results = evaluate(cases, lambda query: collection.retrieve(query, args.limit),
                           (lambda query, rows: collection.answer(query, rows)["answer"]) if args.answers else None)
    for r in results:
        mark = {True: "pass", False: "FAIL", None: "-"}
        print(f"[{r['id']}] sources {mark[r['source_found']]} · answer {mark[r['answer_ok']]}  {r['query'][:80]}  {r['error']}")
    totals = summary(results)
    print(f"Sources found {totals['source_found']} · answers correct {totals['answer_ok']}")
    if args.report:
        Path(args.report).write_text(markdown_report(f"{args.project} · {Path(args.questions).name}", results), encoding="utf-8")


if __name__ == "__main__":
    main()
