"""Score a RAG system against questions that come with known answers and sources.

Pure functions. A runner supplies `retrieve` and `answer` callables, so nothing here loads a model.

Question file (JSON), one shape for every dataset:
    {"queries": [{"id": "q1", "query": "...", "tags": ["revenue"],
                  "expected_output": {"answer": "...", "facts": ["18.3%"], "negative": false,
                                      "sources": [{"document": "a.pdf", "pages": [3, 4]},
                                                  {"any_of": ["x.csv", "y.csv"]}]}}]}
Every field of expected_output is optional. A question with no answer and no facts is scored on sources only.
"""

import json
import re
from pathlib import Path, PurePosixPath

from .evidence import ungrounded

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
