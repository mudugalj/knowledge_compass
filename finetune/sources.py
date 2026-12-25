"""Read-only access to the deterministic MAS610 knowledge sources the training data is built from.

Every passage is produced the same way the app produces it, so the model trains on what it will see:
- document passages are the chunks of the app's own `mas610` index (.rag), labelled `<dataset label>::<location>`;
- exact cell lookups come from `rag_core.bigdata.cells.cell_evidence`, the function the app calls;
- SQL results are real DuckDB queries over the reference Parquet files, rendered by `SqlResult.as_text`.
Nothing here writes to the project.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "data/mas610/reference"
INDEX = ROOT / ".rag"
DATASET_ROOT = ROOT / "data/mas610"
SQL_LABELS = {  # the dataset labels of the app's `sql_big` members
    "taxonomy": "reference/taxonomy.parquet",
    "report_overview": "reference/report_overview.parquet",
    "template_formulas": "reference/template_formulas.parquet",
    "xsd_enumerations": "reference/xsd_enumerations.parquet",
}


@lru_cache(maxsize=None)
def table(name: str) -> pd.DataFrame:
    return pd.read_parquet(REFERENCE / f"{name}.parquet").fillna("")


@lru_cache(maxsize=None)
def db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for name in SQL_LABELS:
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{REFERENCE / (name + '.parquet')}')")
    return con


def sql_row(sql: str, label: str | None = None, limit: int = 50) -> tuple[dict, list[tuple], list[str]]:
    """Run one read-only query and return (evidence row, result rows, columns) exactly as the app renders it."""
    from rag_core.bigdata.text2sql import SqlResult
    cursor = db().execute(sql)
    columns = [d[0] for d in cursor.description]
    rows = cursor.fetchmany(limit + 1)
    truncated = len(rows) > limit
    rows = rows[:limit]
    result = SqlResult(sql=sql, columns=columns, rows=rows, truncated=truncated)
    if label is None:
        used = [n for n in SQL_LABELS if f" {n}" in f" {sql} "]
        label = SQL_LABELS[used[0]] if len(used) == 1 else "Data tables " + ", ".join(used)
    row = {"location": f"{label}::sql", "text": result.as_text(), "source_file": label,
           "kind": "sql", "truncated": truncated}
    return row, rows, columns


@lru_cache(maxsize=None)
def _big_sources():
    from rag_core.ingest import open_collection
    return tuple(open_collection("mas610").big)


def cell_lookup(report: str, cell: str) -> dict | None:
    """The app's exact cell lookup passage for one cell, or None when the app would return nothing."""
    from rag_core.bigdata.cells import cell_evidence
    found = cell_evidence(f"cell {cell} of report {report}", _big_sources())
    if not found:
        return None
    row = found[0]
    return {"location": row["location"], "text": row["text"], "source_file": row["source_file"], "kind": "cell"}


@lru_cache(maxsize=None)
def chunks() -> dict[str, list[dict]]:
    """Document chunks of the app's `mas610` dataset (fixed+metadata index), by dataset label."""
    found: dict[str, list[dict]] = {}
    for status in sorted(INDEX.glob("rag_index_*_fixed+metadata_*.status")):
        meta = json.loads(status.read_text())
        source = Path(meta.get("source", ""))
        try:
            label = source.relative_to(DATASET_ROOT).as_posix()
        except ValueError:
            continue
        if not source.exists():
            continue
        if source.suffix in (".xlsx",):
            label += " (rows)"
        if label in found:
            continue
        index = json.loads(status.with_suffix(".json").read_text())
        found[label] = [{"location": f"{label}::{c['location']}", "text": c["text"],
                         "parent_text": c.get("parent_text") or "", "source_file": label, "kind": "doc"}
                        for c in index["chunks"] if c.get("text", "").strip()]
    return found


def doc_chunks(kind: str) -> list[dict]:
    """kind: faq, guidelines, notice, banking_act, glossary, overview_rows."""
    names = {"faq": "FAQ_MAS610_1003_3_Dec_2024.md", "guidelines": "Guidelines_MAS610_1003_18_Aug_2020.md",
             "notice": "MAS Notice 610_2024.pdf", "banking_act": "Banking Act 1970.pdf", "glossary": "glossary.md",
             "overview_rows": "mas610_reference.xlsx (rows)"}
    for label, rows in chunks().items():
        if label.endswith(names[kind]):
            return rows
    return []
