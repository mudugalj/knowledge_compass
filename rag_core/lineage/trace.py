"""Find the cell a question is about and describe how each SQL level builds it. No model is involved."""

from __future__ import annotations

import re

from ..bigdata.store import connect
from .sqltree import analyse

MAX_LIST = 25
LEVELS = ("L4", "L3", "L2", "L1", "L0")  # report, aggregation, mapping, staging, source
FILTER_ON = ("product_family", "currency", "col_code", "country", "row_code")


def tables(collection) -> dict[str, list]:
    """Cells and SQL from every lineage dataset being searched."""
    out = {"lineage_cells": [], "lineage_sql": []}
    for source in collection.big:
        wanted = [t for t in source.tables if t.name in out]
        if not wanted:
            continue
        db = connect(wanted)
        for table in wanted:
            cursor = db.execute(f'SELECT * FROM "{table.name}"')
            names = [d[0] for d in cursor.description]
            out[table.name] += [dict(zip(names, row)) for row in cursor.fetchall()]
    return out


def named_cell(question: str, ids) -> str | None:
    text = question.casefold()
    hits = [i for i in ids if i.casefold() in text]
    return max(hits, key=len) if hits else None


def summed(levels: list[dict]) -> list[tuple[str, str]]:
    """What each level adds up, read from the parsed SQL so a difference is never left to the model."""
    columns = []
    for item in levels:
        inside = [m.group(1) for out in item["analysis"].get("outputs", [])  # innermost brackets: ROUND(SUM(x) / 1000)
                  if (m := re.search(r"(?i)\bsum\(((?:[^()]|\([^()]*\))*)\)", out.rsplit(" AS ", 1)[0]))]
        if inside:
            what = ", ".join(re.sub(r"\b[A-Za-z_]\w*\.", "", x) for x in inside)
            columns.append((item["level"], what))
    return columns


def narrow(question: str, cells: list[dict], synonyms: dict) -> tuple[list[dict], dict]:
    """Keep cells matching every attribute the question mentions. Returns (cells, what was recognised)."""
    text = " " + re.sub(r"[^a-z0-9_-]+", " ", question.casefold()) + " "
    text = re.sub(r"\b(?:col|column)\s*(\d+)\b", r"col\1", text)
    for phrase, code in synonyms.items():
        text = text.replace(phrase.casefold(), " " + code.casefold() + " ")
    used = {}
    for field in FILTER_ON:
        values = {str(c[field]) for c in cells if c.get(field)}
        said = [v for v in values
                if re.search(rf"(?<![a-z0-9_-]){re.escape(v.casefold()).replace('_', '[_ -]')}(?![a-z0-9_-])", text)]
        if said:
            used[field] = said
            cells = [c for c in cells if str(c.get(field)) in said]
    return cells, used


def trace(question: str, data: dict, synonyms: dict | None = None, order=LEVELS) -> dict:
    """`{"kind": "trace"|"choose"|"none", …}`; every step is listed so the person can see how the cell was found."""
    cells = data["lineage_cells"]
    cell_id = named_cell(question, (c["cell_id"] for c in cells))
    if not cell_id:  # the template reference, e.g. B2_2_I!J9, where the file carries one
        refs = {c["cell_ref"]: c["cell_id"] for c in cells if c.get("cell_ref")}
        cell_id = refs.get(named_cell(question, refs) or "")
    steps = []
    if cell_id:
        matches = [c for c in cells if c["cell_id"] == cell_id]
        steps.append(f"Found the cell name {cell_id}.")
    else:
        matches, used = narrow(question, cells, synonyms or {})
        if not used:
            return {"kind": "none", "steps": ["No cell name or attribute was recognised."], "total": len(cells)}
        steps.append("Matched " + "; ".join(f"{k} = {', '.join(sorted(v))}" for k, v in used.items())
                     + f" → {len(matches)} cell(s).")
    if not matches:
        return {"kind": "none", "steps": steps, "total": len(cells)}
    if len(matches) > 1:
        return {"kind": "choose", "steps": steps, "cells": matches[:MAX_LIST], "total": len(matches)}
    cell = matches[0]
    queries = {r["level"]: r["sql"] for r in data["lineage_sql"] if r["cell_id"] == cell["cell_id"]}
    levels = [lv for lv in order if lv in queries] + sorted(set(queries) - set(order))
    found = [{"level": lv, "sql": queries[lv], "analysis": analyse(queries[lv])} for lv in levels]
    steps.append(f"Read {len(found)} SQL levels: {', '.join(levels) or 'none'}.")
    steps.append("Parsed each query into sources, joins, filters and grouping.")
    checks = []
    for key in ("counterparty_filter", "residence_filter"):
        value = str(cell.get(key) or "")
        if value and " " not in value and found:  # only a single code can be looked for literally
            absent = [f["level"] for f in found if value.casefold() not in f["sql"].casefold()]
            checks.append(f"{key} = {value}: " + (f"not written in {', '.join(absent)}; check the tables or views "
                          "read there." if absent else "written in every level."))
    if columns := summed(found):
        checks.append("Summed at each level: " + " · ".join(f"{level} {what}" for level, what in columns))
    return {"kind": "trace", "steps": steps, "cell": cell, "levels": found, "checks": checks}
