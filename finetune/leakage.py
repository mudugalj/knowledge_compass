"""Keep the app's evaluation questions out of the training data.

Three exclusion rules, applied to every candidate example (see finetune/reports/leakage.md for the counts):
1. near-duplicate question: normalised token overlap >= 0.6 with any evaluation question;
2. same target: the example is about a (report, cell) that an evaluation question asks about;
3. same fact: the example states a count or attribute fact (report x metric) that an evaluation question checks.

Overlap is the Jaccard index over content tokens: lower-cased words, with filler and question words removed and a
light plural strip, so "Which reports do foreign banks submit monthly?" matches "Which reports are submitted
monthly by foreign banks?" (0.6), while "What is in cell J9 of report B2_2_I?" does not match
"What is in cell C8 of report B1?" (the entities differ).
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL_FILES = [ROOT / "data/questions/mas610.json", ROOT / "data/questions/mas610_fundamentals.json"]
THRESHOLD = 0.6
STOP = {"a", "an", "and", "are", "as", "be", "by", "for", "in", "is", "it", "of", "on", "or", "the", "to", "under",
        "with", "what", "which", "who", "how", "does", "do", "did", "this", "that", "there", "me", "i", "can", "you",
        "please", "tell", "give", "about", "according", "its", "their", "from", "at", "has", "have"}

# Reports whose every cell is reserved: the A1 cover sheet is the subject of eight evaluation questions
# (mas610-20 to 25, 31, 40), several of which name an element or a flag rather than a cell address.
RESERVED_REPORTS = {"A1"}

# (report or scope, metric) facts that evaluation questions check. "*" is a ranking over all reports;
# "B2*" is the B2 family total. Kept by hand next to the question ids so a reviewer can check each line.
RESERVED_FACTS = {
    ("*", "cell_count"),            # fund-01, fund-02, fund-06 (max / max / fewest cells)
    ("*", "data_points"),           # mas610-52 (highest number of data points)
    ("*", "formula_count"),         # fund-21 (most calculated cells)
    ("*", "data_type"),             # fund-07 (most common data type)
    ("*", "validation_rules"),      # mas610-16 (reports with no validation rules)
    ("*", "annual_only"),           # mas610-15
    ("*", "frequency_list"),        # mas610-14, mas610-19 (reports by frequency and entity type)
    ("I_FX_IR_I", "cell_count"), ("I_FX_IR_I", "data_points"),
    ("D3_1_II", "cell_count"), ("D3_1_II", "data_points"),          # fund-03
    ("B1", "cell_count"), ("B1", "data_points"), ("B1", "xml_elements"), ("B1", "validation_rules"),  # fund-04, 09, mas610-41
    ("B1", "frequency"), ("B1", "description"), ("B1", "rules"),     # mas610-10, 13, 26, 43, 63
    ("B2", "frequency"), ("B2", "description"),                      # mas610-14, 43
    ("B2*", "cell_count"), ("B2*", "validation_rules"), ("B2*", "data_points"),  # fund-05, fund-11, mas610-53
    ("B2_1", "frequency"), ("B2_1", "dimensions"),                   # fund-10, mas610-27
    ("B2_2_I", "cell_count"), ("B2_2_I", "data_points"),             # mas610-12
    ("D2_I", "cell_count"), ("D2_I", "data_points"), ("D2_I", "formula_count"),  # fund-08, fund-21
    ("B1_2", "xml_elements"),                                        # mas610-28
    ("B1*", "xml_elements"), ("B1*", "annexes"),                     # mas610-18, mas610-54
    ("B1_3", "validation_rules"),                                    # mas610-16
    ("Assets", "group_members"),                                     # mas610-11
    ("Loans and Advances", "dimensions"),                            # mas610-67
}


def tokens(text: str) -> set[str]:
    out = set()
    for word in re.findall(r"[a-z0-9_]+", text.casefold()):
        if word in STOP:
            continue
        if len(word) > 4 and word.endswith("ed"):    # submitted -> submit, listed -> list
            word = word[:-2]
            word = word[:-1] if word[-1] == word[-2] else word
        elif len(word) > 3 and word.endswith("s") and not word.endswith("ss") and "_" not in word:
            word = word[:-1]
        out.add(word)
    return out


def overlap(a: str, b: str) -> float:
    x, y = tokens(a), tokens(b)
    return len(x & y) / len(x | y) if x and y else 0.0


@lru_cache(maxsize=None)
def eval_questions() -> tuple[tuple[str, str], ...]:
    found = []
    for path in EVAL_FILES:
        for q in json.loads(path.read_text(encoding="utf-8"))["queries"]:
            found.append((q["id"], q["query"]))
    return tuple(found)


@lru_cache(maxsize=None)
def eval_cells() -> frozenset[tuple[str, str]]:
    """(report, cell) pairs named in evaluation questions, e.g. 'report B1 cell C9', 'cell C5 on the A1 sheet'."""
    from .sources import table
    reports = set(table("taxonomy")["report"]) | set(table("report_overview")["report"]) | {"ZZ9"}
    pairs = set()
    for _, query in eval_questions():
        names = [t for t in re.findall(r"\b[A-Z][A-Z0-9_]*\b", query) if t in reports]
        cells = [c for c in re.findall(r"\b[A-Z]{1,3}[0-9]{1,5}\b", query) if c not in reports]
        pairs |= {(r, c) for r in names for c in cells}
    return frozenset(pairs)


def nearest(question: str) -> tuple[float, str]:
    return max(((overlap(question, q), qid) for qid, q in eval_questions()), default=(0.0, ""))


def reason(example_meta: dict) -> str | None:
    """Why an example must be excluded, or None. `example_meta` carries question, report, cells and facts."""
    score, qid = nearest(example_meta["question"])
    if score >= THRESHOLD:
        return f"near-duplicate of {qid} ({score:.2f})"
    for report, cell in example_meta.get("cells", []):
        if report in RESERVED_REPORTS:
            return f"reserved report {report}"
        if (report, cell) in eval_cells():
            return f"evaluation cell {report} {cell}"
    for report in example_meta.get("reports", []):
        if report in RESERVED_REPORTS:
            return f"reserved report {report}"
    for fact in example_meta.get("facts", []):
        if tuple(fact) in RESERVED_FACTS:
            return f"evaluation fact {fact[0]} {fact[1]}"
        scope, metric = fact
        if scope.startswith("B2") and (("B2*", metric) in RESERVED_FACTS) and example_meta.get("family_scope"):
            return f"evaluation fact B2* {metric}"
    return None
