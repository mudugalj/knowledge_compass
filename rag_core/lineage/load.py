"""Flatten a cell lineage JSON into two tables: one row per cell, and one row per cell and SQL level.

The reader does not depend on exact nesting. Any object with a `cell_id`, or keyed by a cell name and holding SQL,
is a cell. Keys such as L4_SQL or l0sql are SQL, wherever they sit inside the cell.
"""

from __future__ import annotations

import json
from pathlib import Path
import re

import duckdb

SQL_KEY = re.compile(r"^(l\d+)[\s_-]*(?:sql|query)$", re.I)
ID_KEYS = ("cell_id", "cellid", "cell_name")
NAMED_CELL = re.compile(r"_col\d+$", re.I)


def clean(key: str) -> str:
    return re.sub(r"\W+", "_", key.strip()).strip("_").lower()


def _collect(node, found: dict, listed: set, key: str = ""):
    """Walk the whole document. `found` gets one record per cell, `listed` every cell name mentioned."""
    if isinstance(node, list):
        for item in node:
            if isinstance(item, str) and NAMED_CELL.search(item):
                listed.add(item)
            _collect(item, found, listed, key)
        return
    if not isinstance(node, dict):
        return
    lower = {clean(k): v for k, v in node.items()}
    name = next((str(lower[k]) for k in ID_KEYS if lower.get(k)), key if NAMED_CELL.search(key) else "")
    if name:
        record = found.setdefault(name, {"attributes": {}, "sql": {}})
        _describe(node, record)
        return
    for child, value in node.items():
        _collect(value, found, listed, str(child))


def _describe(node: dict, record: dict):
    for key, value in node.items():
        if match := SQL_KEY.match(clean(key)):
            text = "\n".join(map(str, value)) if isinstance(value, list) else str(value or "")
            if text.strip():
                record["sql"][match[1].upper()] = text.strip()
        elif isinstance(value, dict):
            _describe(value, record)  # e.g. a "queries" or "filters" block
        elif value not in (None, "") and clean(key) not in ID_KEYS:
            record["attributes"][clean(key)] = ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _from_name(name: str, attributes: dict):
    """<report>_<currency>_<product>_<country>_col<n>: split around the product, both ends may contain `_`."""
    product = attributes.get("product_family") or attributes.get("product_famil") or ""
    if product:
        attributes["product_family"] = product
        attributes.pop("product_famil", None)
    match = re.match(rf"^(.*)_([A-Za-z]{{3}})_{re.escape(product)}_(.*)_(col\d+)$", name, re.I) if product else None
    if match:
        for key, value in zip(("report", "currency", "country", "col_code"), match.groups()):
            attributes.setdefault(key, value)


def parse(data) -> tuple[list[dict], list[dict], list[str]]:
    """(cells, sql rows, notes). Notes say what did not add up, so nothing is dropped silently."""
    found, listed = {}, set()
    _collect(data, found, listed)
    if not found:
        raise ValueError("No cells found. Each cell needs a cell_id, or a key ending in _col<number>.")
    cells, sql = [], []
    for name, record in found.items():
        _from_name(name, record["attributes"])
        record["attributes"].pop("cell_id", None)
        cells.append({"cell_id": name, **record["attributes"]})
        sql += [{"cell_id": name, "level": level, "sql": text} for level, text in sorted(record["sql"].items())]
    notes = [f"{len(cells):,} cells, {len(sql):,} SQL queries."]
    total = next((v for k, v in data.items() if clean(k) == "total_cells"), None) if isinstance(data, dict) else None
    if total is not None and str(total) != str(len(cells)):
        notes.append(f"The file says {total} total cells; {len(cells)} were found with details.")
    if missing := sorted(listed - set(found)):
        notes.append(f"{len(missing)} listed cells have no details, e.g. {', '.join(missing[:3])}.")
    if bare := [c["cell_id"] for c in cells if not found[c["cell_id"]]["sql"]]:
        notes.append(f"{len(bare)} cells have no SQL, e.g. {', '.join(bare[:3])}.")
    return cells, sql, notes


def write(data, folder: Path) -> list[str]:
    cells, sql, notes = parse(data)
    folder.mkdir(parents=True, exist_ok=True)
    columns = list(dict.fromkeys(k for row in cells for k in row))
    db = duckdb.connect()
    for name, rows, names in (("lineage_cells", cells, columns), ("lineage_sql", sql, ["cell_id", "level", "sql"])):
        if not rows:
            continue
        db.execute(f"CREATE TABLE {name} (" + ", ".join(f'"{c}" VARCHAR' for c in names) + ")")
        db.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * len(names))})",
                       [[row.get(c) for c in names] for row in rows])
        db.execute(f"COPY {name} TO '{str(folder / (name + '.parquet')).replace(chr(39), chr(39) * 2)}' (FORMAT parquet)")
    (folder / "glossary.md").write_text(
        "# Cell lineage tables\n\n## lineage_cells\nOne row per report cell: " + ", ".join(columns) + ".\n\n"
        "## lineage_sql\nOne row per cell and level: `cell_id`, `level` (L0 to L4), `sql`.\n", encoding="utf-8")
    return notes


def load_file(path: Path, folder: Path) -> list[str]:
    return write(json.loads(path.read_text(encoding="utf-8")), folder)
