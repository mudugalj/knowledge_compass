"""Layer 2, ontology: what does the cell mean and which rules govern it?

get_definition returns the cell's taxonomy facts, the filters it stands for (from the cell map in metrics.yaml),
the rules in ontology.yaml that govern it, matched by dimension (deposit type, residency, counterparty type,
currency), each with its source document, location and quote, and the formula cells it feeds.
"""

from __future__ import annotations

import re

from ..bigdata.cells import formula_refs, mentions
from .common import FORMULAS, ONTOLOGY, KnowledgeError, NotMapped, cell_id, formula_rows, read_yaml, relative, split_cell_id
from .semantic import cell_filters, cell_map
from .taxonomy import by_address, describe


def ontology() -> dict:
    return read_yaml(ONTOLOGY)


def _applies(rule: dict, report: str, filters: dict) -> bool:
    forms = rule.get("forms") or ["*"]
    if "*" not in forms and report not in forms:
        return False
    for key, values in (rule.get("applies_to") or {}).items():
        if "*" in values:
            continue
        if filters.get(key) not in values:
            return False
    return True


def _with_sources(rule: dict, documents: dict) -> dict:
    sources = []
    for source in rule.get("sources", []):
        doc = documents.get(source.get("document"), {})
        sources.append({**source, "title": doc.get("title", source.get("document")), "file": doc.get("file"),
                        "document_date": doc.get("effective_date")})
    keep = ("id", "title", "rule", "dimension", "effective_date", "provenance", "reviewed", "refines", "refined_by",
            "example")
    return {**{k: rule[k] for k in keep if k in rule}, "sources": sources}


def rules_for(report: str, filters: dict) -> list[dict]:
    """The rules that govern a cell with these filters, later and more specific sources right after what they refine."""
    data = ontology()
    found = [_with_sources(r, data.get("documents", {})) for r in data.get("rules", []) if _applies(r, report, filters)]
    order = {r["id"]: i for i, r in enumerate(found)}
    return sorted(found, key=lambda r: (order.get(r.get("refines"), order[r["id"]]), bool(r.get("refines"))))


def _sort_key(address: str):
    column, row = re.match(r"([A-Z]+)([0-9]+)", address).groups()
    return (len(column), column, int(row))


def feeds(report: str, cell: str) -> list[dict]:
    """Formula cells of the same form that use this cell, e.g. J9 feeds N9 (row total) and J14 (column total)."""
    used = [r for r in formula_rows() if r["report"] == report and r["cell"] != cell and r.get("formula")
            and mentions(formula_refs(str(r["formula"])), cell)]
    return [{"cell_id": cell_id(report, r["cell"]), "label": r.get("label") or "", "formula": r["formula"]}
            for r in sorted(used, key=lambda r: _sort_key(r["cell"]))]


def get_definition(cell: str) -> dict:
    """Meaning and rules of one cell, by MAS address ('B2_2_I!J9') or alias."""
    parts = split_cell_id(cell)
    if not parts:
        raise KnowledgeError(f"'{cell}' is not a cell address. Use the form code and cell, e.g. B2_2_I!J9.")
    report, address = parts
    row = by_address(report, address)
    formula = next((r for r in formula_rows() if r["report"] == report and r["cell"] == address), None)
    if row is None and formula is None:
        raise KnowledgeError(f"No cell {cell_id(report, address)} in the taxonomy or the form formulas.")
    if row is None:  # a total on the form: no XML element of its own, computed from other cells
        refs = re.findall(r"\$?[A-Z]{1,3}\$?[0-9]+(?::\$?[A-Z]{1,3}\$?[0-9]+)?", str(formula["formula"]).upper())
        return {"cell_id": cell_id(report, address), "kind": "formula", "label": formula.get("label") or "",
                "formula": formula["formula"], "inputs": [r.replace("$", "") for r in refs],
                "rules": [], "feeds": feeds(report, address), "filters": {}, "metric": None,
                "sources": [relative(FORMULAS)]}
    facts = describe(row)
    try:
        filters = cell_filters(report, address)
        mapped, gap = True, ""
    except NotMapped as exc:
        filters, mapped, gap = {}, False, str(exc)
    mapping = cell_map(report)
    of_which = "of which" in facts["column_header"].casefold()
    rules = rules_for(report, filters)
    return {
        "cell_id": facts["cell_id"], "kind": "data", "cell": facts, "filters": filters, "mapped": mapped,
        "mapping_gap": gap, "metric": (mapping or {}).get("metric"), "rules": rules, "feeds": feeds(report, address),
        "note": ("An 'of which' column: a part of the column before it, not added again into the row total."
                 if of_which else ""),
        "validation_rules": facts["rule_ids"] or "[TODO] none in our data for this cell",
        "sources": [relative(ONTOLOGY), facts["source"]],
    }


__all__ = ["feeds", "get_definition", "ontology", "rules_for"]
