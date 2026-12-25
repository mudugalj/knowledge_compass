"""Run a return's lineage (L0 source → L4 report) in DuckDB and check that each level adds up to the next.

A return file names its source tables (L0 data), its reference tables (mapping rules) and a pipeline: for each
layer, the SELECT that builds each table from the layer below. Every cell then carries one query per layer that
selects its own slice. `reconcile` runs a cell's five queries and compares them: the same records at L0, L1 and
L2, and the same amount at L2, L3 and L4. A difference is a finding about the lineage, never rounded away.

Works on the samples in data/mas610_lineage; the same checks are meant for the organisation's real files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

import duckdb

LAYERS = ("L0", "L1", "L2", "L3", "L4")  # built bottom-up: source, staging, mapping, aggregation, report
NAME = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$")


def _qualified(name: str) -> str:
    if not NAME.match(name):
        raise ValueError(f"Table names must be schema.table in lower case: {name!r}")
    return name


def build(spec: dict, folder: Path) -> duckdb.DuckDBPyConnection:
    """An in-memory database with every layer of the return built, bottom-up."""
    db = duckdb.connect()
    schemas = {layer["schema"] for layer in spec["layers"].values()}
    for schema in sorted(schemas):
        db.execute(f"CREATE SCHEMA {schema}")
    for group in ("sources", "reference"):
        for name, file in spec.get(group, {}).items():
            path = (folder / file).resolve()
            if not path.is_relative_to(folder.resolve()):
                raise ValueError(f"{file} is outside the return's folder.")
            db.execute(f"CREATE TABLE {_qualified(name)} AS SELECT * FROM read_csv(?, header = true)", [str(path)])
    for layer in LAYERS[1:]:
        for name, select in spec["pipeline"].get(layer, {}).items():
            db.execute(f"CREATE TABLE {_qualified(name)} AS {select}")
    return db


@dataclass
class Level:
    level: str
    rows: int
    ids: list = field(default_factory=list)  # first column of L0–L2: the records the cell is made of
    amount: float | None = None  # S$'000, where the level's result carries an SGD amount


@dataclass
class Check:
    cell_id: str
    levels: list[Level]
    findings: list[str]

    @property
    def ok(self) -> bool:
        return not self.findings


def _amount(columns: list[str], rows: list[tuple]) -> float | None:
    """The cell's amount in S$'000 from a level's result: an *_sgd_000 column, else the sum of balance_sgd."""
    if not rows:
        return 0.0
    names = [c.lower() for c in columns]
    if (i := next((n for n, c in enumerate(names) if c.endswith("sgd_000")), None)) is not None:
        return float(sum(r[i] or 0 for r in rows))
    if "balance_sgd" in names:
        i = names.index("balance_sgd")
        return round(sum(float(r[i] or 0) for r in rows) / 1000, 0)
    return None


def reconcile(db: duckdb.DuckDBPyConnection, cell: dict) -> Check:
    """Run the cell's L4…L0 queries and say where the levels disagree."""
    levels = []
    for layer in reversed(LAYERS):
        sql = cell.get(f"{layer}_SQL")
        if not sql:
            continue
        cursor = db.execute(sql)
        columns = [d[0] for d in cursor.description]
        rows = cursor.fetchall()
        ids = sorted(str(r[0]) for r in rows) if layer in ("L0", "L1", "L2") else []
        levels.append(Level(layer, len(rows), ids, _amount(columns, rows)))
    findings = []
    by = {lv.level: lv for lv in levels}
    missing = [layer for layer in LAYERS if layer not in by]
    if missing:
        findings.append(f"No query for {', '.join(missing)}.")
    record_sets = {lv.level: lv.ids for lv in levels if lv.level in ("L0", "L1", "L2")}
    if len({tuple(v) for v in record_sets.values()}) > 1:
        findings.append("The records differ between levels: " +
                        "; ".join(f"{k} {', '.join(v) or 'none'}" for k, v in record_sets.items()))
    amounts = {lv.level: lv.amount for lv in levels if lv.amount is not None and lv.level in ("L2", "L3", "L4")}
    if len(set(amounts.values())) > 1:
        findings.append("The amounts differ between levels: " + "; ".join(f"{k} {v:g}" for k, v in amounts.items()))
    expected = cell.get("expected_value")
    if expected is not None and "L4" in by and by["L4"].amount != float(expected):
        findings.append(f"L4 gives {by['L4'].amount:g}; the expected value is {expected}.")
    return Check(cell["cell_id"], levels, findings)


def reads(sql: str, schemas) -> set[str]:
    """Which of the given schemas a query reads from (FROM or JOIN): how layers connect."""
    found = re.findall(r"(?i)\b(?:from|join)\s+([a-z_][a-z0-9_]*)\.[a-z_]", sql)
    return {s.lower() for s in found if s.lower() in schemas}


__all__ = ["Check", "LAYERS", "Level", "build", "reads", "reconcile"]
