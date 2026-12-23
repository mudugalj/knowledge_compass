"""Count business dimensions across mapped cells, independently of the passage limit."""

from dataclasses import dataclass
from pathlib import Path
import re

from .storage import checksum


DATASET = "MAS610 · Product families"
COLUMNS = ("family_code", "product_family", "report", "cell", "dimensions", "metric",
           "xpath", "sample_path", "catalog_line")


@dataclass(frozen=True)
class FamilyQuery:
    code: str = ""  # An empty code requests every family in this mapping.


def grouped_question(question):
    """The family in a parenthetical example is not a filter on a grouped question."""
    return bool(re.search(r"\bdimensions?\b", question, re.I) and re.search(
        r"\b(?:(?:each|every|per|all|by|across|different)\s+(?:the\s+)?(?:product\s+)?famil(?:y|ies)"
        r"|product\s+families|(?:product\s+)?family[- ]wise)\b", question, re.I))


def _words(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def family_query(question, catalog):
    """Resolve exact family names from the mapping. Never send user text to SQL."""
    if not re.search(r"\bdimensions?\b", question, re.I):
        return None
    if re.search(r"[=<>]|\b(?:rows?|records?|sum|average|minimum|maximum)\b", question, re.I):
        return None
    if re.search(r"\b(?:report|form|section)\s+[A-Z]\d|\b[A-Z]\d+(?:_\w+)*\b", question, re.I):
        raise ValueError("The dimension count covers all reports. For one report use an exact report= filter on the cell table.")
    if grouped_question(question):
        return FamilyQuery()
    text = " " + _words(question) + " "
    direct = [code for code, name in catalog["families"].items()
              if f" {_words(name)} " in text or re.search(
                  rf"\b(?:family|for|of)\s+{re.escape(code)}\b", question, re.I)]
    if len(direct) > 1:
        raise ValueError("Ask for one product family or for each product family.")
    if direct and re.search(r"\b(count|many|number|list|which|show|what|give)\b", question, re.I):
        return FamilyQuery(direct[0])
    if re.search(r"\b(count|how many|number of)\b", question, re.I):
        raise ValueError("Name a mapped product family or ask for the count of dimensions for each product family.")
    return None


def check_inputs(catalog):
    """A changed source invalidates both the derived Markdown and the prepared table."""
    for role, info in catalog["inputs"].items():
        path = Path(info["path"])
        if not path.is_file() or checksum(path) != info["digest"]:
            raise ValueError(f"The linked {role} changed or is unavailable. Refresh the product family dataset.")


def summarize(rows, catalog, code=""):
    """Collapse repeated dimension IDs. Keep one traceable cell example per distinct ID."""
    groups = {key: {"code": key, "name": name, "cells": 0, "reports": set(), "evidence": {}}
              for key, name in catalog["families"].items() if not code or key == code}
    for number, key, name, report, cell, fields, metric, path, seen, line in rows:
        if key not in groups:
            continue
        group = groups[key]
        if name != group["name"] or not path or not fields:
            raise ValueError("Invalid family mapping. Refresh the product family dataset.")
        group["cells"] += 1
        group["reports"].add(report)
        for dimension in fields.split():
            if dimension not in catalog["dimensions"]:
                raise ValueError(f"Unknown dimension {dimension}. Recheck the dimension dictionary.")
            group["evidence"].setdefault(dimension, {
                "id": dimension, "name": catalog["dimensions"][dimension], "report": report,
                "cell": cell, "record": number, "catalog_line": int(line), "metric": metric,
                "xpath": path, "sample_path": seen == "yes"})
    for group in groups.values():
        evidence = group["evidence"]
        group["reports"] = sorted(group["reports"])
        group["count"] = len(evidence) if group["cells"] else None
        group["other"] = len(evidence.keys() - {"PRODUCT"}) if group["cells"] else None
        group["evidence"] = [evidence[k] for k in sorted(evidence)]
    return list(groups.values())


def query_families(cursor, binding, plan, table, marker, field):
    """Scan the full checked import. Neither top-k nor an LLM determines a total."""
    catalog = binding["family_catalog"]
    check_inputs(catalog)
    columns = ", ".join(field(k) for k in COLUMNS)
    cursor.execute(f"SELECT _rag_row, {columns} FROM {table} WHERE _rag_import={marker} ORDER BY _rag_row",
                   (binding["import_id"],))
    def rows():
        while batch := cursor.fetchmany(1024):
            yield from batch

    groups = summarize(rows(), catalog, plan.code)
    return [{"groups": groups, "excluded": catalog["excluded"],
             "inputs": {k: Path(v["path"]).name for k, v in catalog["inputs"].items()}}]


def describe_families(summary):
    rows = summary["groups"]
    labels = [f"{g['code']} · {g['name']} — {g['count']} including PRODUCT, {g['other']} excluding it"
              if g["count"] is not None else f"{g['name']} — no mapped cells" for g in rows]
    if len(rows) == 1:
        labels.append("Dimensions · " + ", ".join(d["id"] for d in rows[0]["evidence"]))
    return ("Distinct business dimensions across XSD-linked cells in the sample mapping.\n" +
            "\n".join(labels))
