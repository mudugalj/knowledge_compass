"""Build mas610.json from mas610_questions.md.

Each question gets the document(s) that should answer it, from its legend tag ([P] PDF, [R] reference CSV,
[X] Excel template, [S] schema/XML, [M] several, [N] negative). Questions about report_overview.csv get a
checked answer computed from the CSV itself, so expected values are never typed by hand.

    python data/questions/build_mas610.py
"""

import json
import re
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
OVERVIEW = HERE.parent / "mas610_raw" / "report_overview.csv"  # facts are computed from the raw table
NOTICES = {"notice": "MAS Notice 610_2024.pdf", "guidelines": "Guidelines for Notice 610 and 1003 dated 18 Aug 2020.pdf",
           "faq": "Frequently Asked Questions 3 Dec 2024.pdf", "act": "Banking Act 1970.pdf"}
# prep/mas610_docs.py turns these two PDFs into Markdown; either file counts as the right source.
CONVERTED = {NOTICES["guidelines"]: "Guidelines_MAS610_1003_18_Aug_2020.md",
             NOTICES["faq"]: "FAQ_MAS610_1003_3_Dec_2024.md"}


def either(*names: str) -> list[str]:
    return [n for name in names for n in [name] + ([CONVERTED[name]] if name in CONVERTED else [])]


BY_TAG = {"P": {"any_of": either(NOTICES["notice"], NOTICES["guidelines"], NOTICES["faq"])},
          "R": {"any_of": ["mas610_reference.xlsx", "taxonomy.parquet"]},
          "X": {"any_of": ["taxonomy.parquet", "template_formulas.parquet"]},
          "S": {"any_of": ["mas610_reference.xlsx", "xsd_enumerations.parquet", "taxonomy.parquet"]}}
SPECIFIC = {8: NOTICES["act"], 9: NOTICES["act"], 34: NOTICES["guidelines"], 38: NOTICES["guidelines"],
            35: NOTICES["faq"], 36: NOTICES["faq"], 37: NOTICES["faq"], 45: NOTICES["act"]}
CONVERSATION = range(47, 52)


def parse(markdown: str) -> list[tuple[int, str, str, str]]:
    """(number, tag, section, question) for each numbered line."""
    out, section = [], ""
    for line in markdown.splitlines():
        if line.startswith("## "):
            section = line[3:].split(". ", 1)[-1]
        found = re.match(r"(\d+)\.\s+(?:\*\*\[(\w)\]\*\*\s+)?(.*)", line)
        if found:
            out.append((int(found[1]), found[2] or "", section, found[3].strip()))
    return out


def computed(table: pd.DataFrame) -> dict[int, list[str]]:
    """Facts that must appear in a correct answer, derived from report_overview.csv."""
    points = pd.to_numeric(table["data_points"], errors="coerce")
    rules = pd.to_numeric(table["validation_rules"], errors="coerce")
    top = table.loc[points.idxmax()]
    b2 = table[table["report"].str.startswith("B2")]
    row = lambda report: table[table["report"] == report].iloc[0]  # noqa: E731
    return {
        10: [row("B1")["report_name"].split(" - ")[0]],
        12: [str(int(row("B2_2_I")["data_points"]))],
        13: [row("B1")["SG-inc: Consolidated"]],
        14: ["B1", "B2"],
        52: [top["report"], str(int(points.max()))],
        53: [str(int(pd.to_numeric(b2["validation_rules"], errors="coerce").sum()))],
        43: [row("B1")["Foreign banks"], row("B2")["Foreign banks"]],
        16: [str(table[rules.fillna(0) == 0]["report"].iloc[0])],
    }


def build() -> dict:
    table = pd.read_csv(OVERVIEW, dtype=str)
    facts = computed(table)
    queries = []
    for number, tag, section, question in parse((HERE / "mas610_questions.md").read_text(encoding="utf-8")):
        if number > 66 or number in CONVERSATION:
            continue
        expected: dict = {}
        if tag in BY_TAG:
            expected["sources"] = [{"any_of": either(SPECIFIC[number])}] if number in SPECIFIC else [BY_TAG[tag]]
        if tag == "N":
            expected["negative"] = number in {55, 56, 58, 59, 60}
        if number in facts:
            expected["facts"] = facts[number]
        queries.append({"id": f"mas610-{number:02d}", "query": question, "tags": [section.lower(), tag] if tag else [section.lower()],
                        "expected_output": expected})
    return {"dataset_id": "mas610-artefacts-v1", "synthetic": False, "queries": queries}


if __name__ == "__main__":
    document = build()
    (HERE / "mas610.json").write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    checked = sum(bool(q["expected_output"].get("facts")) for q in document["queries"])
    print(f"{len(document['queries'])} questions written, {checked} with computed facts")
