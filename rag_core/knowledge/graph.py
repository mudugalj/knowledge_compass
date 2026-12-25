"""Layer 4, facts graph: which contracts and customers make up the number?

Two DuckDB tables, built from bank records (synthetic in development), the rules and the taxonomy, never by a model:

    nodes(id, kind, label, source, effective_date, version, provenance)
    edges(src, rel, dst, amount, report_date, source, provenance)

provenance is extracted (read from a record or document), inferred (derived by a registered metric or by us) or
confirmed (signed off by a person). CONTRIBUTES_TO amounts are computed by DuckDB with the metric's record_amount,
so the contributions of a cell add up to get_cell_value. get_lineage reads them back, masking names by default.

Build a file copy with:  python -m rag_core.knowledge.graph   (writes data/mas610_kl/facts.duckdb)
"""

from __future__ import annotations

from pathlib import Path
import sys

import duckdb

from .common import FACTS, METRICS, ONTOLOGY, SYNTHETIC, NotMapped, cell_id, relative, taxonomy_rows
from .ontology import ontology, rules_for
from .semantic import _check_references, build_sql, cell_filters, connect, get_cell_value, metric_definition, registry

SCHEMA = """
CREATE TABLE nodes (id VARCHAR PRIMARY KEY, kind VARCHAR, label VARCHAR, source VARCHAR, effective_date DATE,
                    version VARCHAR, provenance VARCHAR);
CREATE TABLE edges (src VARCHAR, rel VARCHAR, dst VARCHAR, amount DOUBLE, report_date DATE, source VARCHAR,
                    provenance VARCHAR);
"""
_cache: dict = {}


def _stamp(data_dir: Path) -> tuple:
    files = sorted(Path(data_dir).glob("*")) + [ONTOLOGY, METRICS]
    return tuple((str(f), f.stat().st_mtime_ns) for f in files if f.exists())


def build_graph(report_date: str | None = None, data_dir: Path = SYNTHETIC) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB holding nodes and edges for these report dates (all dates in the data when None)."""
    data_dir = Path(data_dir)
    db, manifest = connect(data_dir)
    db.execute(SCHEMA)
    dates = [str(report_date)] if report_date else [str(d) for d in manifest.get("report_dates") or []]
    version = str(manifest.get("version", 1))
    tables = manifest.get("tables") or {}
    src = {name: f"{relative(data_dir)}/{file}" for name, file in tables.items()}
    node = "INSERT OR IGNORE INTO nodes VALUES (?, ?, ?, ?, CAST(? AS DATE), ?, ?)"
    edge = "INSERT INTO edges VALUES (?, ?, ?, ?, CAST(? AS DATE), ?, ?)"
    first = dates[0] if dates else None

    # Bank records: customers, deposits and what they are.
    db.execute(f"""INSERT OR IGNORE INTO nodes SELECT 'customer:' || customer_id, 'Customer', name, ?,
                   CAST(? AS DATE), ?, 'extracted' FROM customers""", [src["customers"], first, version])
    db.execute(f"""INSERT OR IGNORE INTO nodes SELECT 'deposit:' || deposit_id, 'Deposit',
                   deposit_id || ' · ' || currency || ' ' || format('{{:,.2f}}', CAST(balance AS DOUBLE)), ?, report_date,
                   ?, 'extracted' FROM deposits""", [src["deposits"], version])
    for code_column, kind, prefix, table in (("residency", "Residency", "residency", "customers"),
                                             ("counterparty_type", "CounterpartyType", "counterparty", "customers"),
                                             ("deposit_type", "DepositType", "deposit_type", "deposits"),
                                             ("currency", "Currency", "currency", "deposits")):
        db.execute(f"""INSERT OR IGNORE INTO nodes SELECT DISTINCT '{prefix}:' || {code_column}, '{kind}', {code_column},
                       ?, NULL, ?, 'extracted' FROM {table} WHERE {code_column} IS NOT NULL""",
                   [relative(ONTOLOGY), version])
    for rel, sql, source in (
            ("HOLDS", "SELECT 'customer:' || customer_id, 'deposit:' || deposit_id, report_date FROM deposits", "deposits"),
            ("HAS_RESIDENCY", "SELECT 'customer:' || customer_id, 'residency:' || residency, NULL FROM customers "
                              "WHERE residency IS NOT NULL", "customers"),
            ("CLASSIFIED_AS", "SELECT 'customer:' || customer_id, 'counterparty:' || counterparty_type, NULL "
                              "FROM customers WHERE counterparty_type IS NOT NULL", "customers"),
            ("HAS_TYPE", "SELECT 'deposit:' || deposit_id, 'deposit_type:' || deposit_type, report_date FROM deposits",
             "deposits"),
            ("DENOMINATED_IN", "SELECT 'deposit:' || deposit_id, 'currency:' || currency, report_date FROM deposits",
             "deposits")):
        db.execute(f"INSERT INTO edges SELECT s, '{rel}', d, NULL, r, ?, 'extracted' FROM ({sql}) AS t(s, d, r)",
                   [src[source]])

    # Documents and rules (ontology), each rule pointing to where it is written.
    data = ontology()
    for key, doc in data.get("documents", {}).items():
        db.execute(node, [f"doc:{key}", "SourceDocument", doc.get("title"), doc.get("file"), doc.get("effective_date"),
                          str(data.get("version", 1)), "extracted"])
    for rule in data.get("rules", []):
        db.execute(node, [f"rule:{rule['id']}", "Definition", f"{rule['id']} · {rule.get('title', '')}",
                          relative(ONTOLOGY), rule.get("effective_date"), str(data.get("version", 1)), rule.get("provenance")])
        for source in rule.get("sources", []):
            db.execute(edge, [f"rule:{rule['id']}", "DOCUMENTED_IN", f"doc:{source['document']}", None, None,
                              source.get("location"), rule.get("provenance")])
        if rule.get("refines"):
            db.execute(edge, [f"rule:{rule['id']}", "REFINES", f"rule:{rule['refines']}", None, None,
                              relative(ONTOLOGY), rule.get("provenance")])

    # Metrics, the tables they read, and every mapped cell with its contributions.
    metrics_file = relative(METRICS)
    for report, mapping in registry().get("cell_maps", {}).items():
        metric = metric_definition(mapping["metric"])
        db.execute(node, [f"metric:{metric['name']}", "Metric", f"{metric['name']} ({metric['status']})", metrics_file,
                          metric.get("effective_date"), str(metric.get("version", 1)), metric.get("provenance")])
        for table in [metric["base_table"]] + list(metric["joins"]):
            name = table.split()[0]
            db.execute(node, [f"table:{name}", "Table", name, src.get(name, name), None, version, "extracted"])
            db.execute(edge, [f"metric:{metric['name']}", "SOURCED_FROM", f"table:{name}", None, None, metrics_file,
                              metric.get("provenance")])
        for date in dates:
            _check_references(db, metric, date)  # a missing FX rate stops the build: no silent gaps in lineage
        keys = metric["record_keys"]
        for row in taxonomy_rows():
            if row["report"] != report or not row.get("dimensions"):
                continue
            try:
                filters = cell_filters(report, row["cell"])
            except NotMapped:
                continue
            target = f"cell:{cell_id(report, row['cell'])}"
            db.execute(node, [target, "ReportCell", f"{cell_id(report, row['cell'])} · {row['row_label']} × "
                              f"{row['column_header']}", "data/mas610/reference/taxonomy.parquet", "2024-07-01", "1",
                              "extracted"])
            db.execute(edge, [target, "DEFINED_BY", f"metric:{metric['name']}", None, None, metrics_file,
                              metric.get("provenance")])
            for rule in rules_for(report, filters):
                db.execute(edge, [target, "GOVERNED_BY", f"rule:{rule['id']}", None, None, relative(ONTOLOGY), "inferred"])
            for date in dates:
                sql, params = build_sql(metric, filters, date,
                                        select=f"{keys['deposit']} AS deposit_id, {metric['record_amount']} AS amount")
                db.execute(f"INSERT INTO edges SELECT 'deposit:' || deposit_id, 'CONTRIBUTES_TO', ?, "
                           f"CAST(amount AS DOUBLE), CAST(? AS DATE), ?, 'inferred' FROM ({sql}) AS contributions",
                           [target, date, f"{metrics_file}#{metric['name']}"] + params)
    return db


def graph(report_date: str | None = None, data_dir: Path = SYNTHETIC) -> duckdb.DuckDBPyConnection:
    """build_graph, reused until a data, ontology or registry file changes."""
    key = (str(Path(data_dir).resolve()), report_date, _stamp(data_dir))
    if key not in _cache:
        _cache.clear()
        _cache[key] = build_graph(report_date, data_dir)
    return _cache[key]


def mask_name(customer_id: str) -> str:
    return f"{customer_id} (name masked)"


def get_lineage(cell: str, report_date: str | None = None, *, mask: bool = True, data_dir: Path = SYNTHETIC) -> dict:
    """Deposits and customers that make up a cell, with amounts that add up to the cell value."""
    figure = get_cell_value(cell, report_date, data_dir=data_dir)
    key, date = figure["cell_id"], figure["report_date"]
    db = graph(date, data_dir).cursor()
    rows = db.execute("""
        SELECT e.src, dn.label, e.amount, h.src, cn.label,
               (SELECT any_value(dst) FROM edges WHERE src = h.src AND rel = 'HAS_RESIDENCY'),
               (SELECT any_value(dst) FROM edges WHERE src = h.src AND rel = 'CLASSIFIED_AS'),
               (SELECT any_value(dst) FROM edges WHERE src = e.src AND rel = 'HAS_TYPE'),
               (SELECT any_value(dst) FROM edges WHERE src = e.src AND rel = 'DENOMINATED_IN'),
               e.provenance, e.source
        FROM edges e
        JOIN nodes dn ON dn.id = e.src
        JOIN edges h ON h.dst = e.src AND h.rel = 'HOLDS'
        JOIN nodes cn ON cn.id = h.src
        WHERE e.rel = 'CONTRIBUTES_TO' AND e.dst = ? AND e.report_date = CAST(? AS DATE)
        ORDER BY e.src""", [f"cell:{key}", date]).fetchall()
    total = db.execute("SELECT COALESCE(SUM(amount), 0) FROM edges WHERE rel = 'CONTRIBUTES_TO' AND dst = ? "
                       "AND report_date = CAST(? AS DATE)", [f"cell:{key}", date]).fetchone()[0]
    governed = [r[0].removeprefix("rule:") for r in db.execute(
        "SELECT dst FROM edges WHERE src = ? AND rel = 'GOVERNED_BY' ORDER BY dst", [f"cell:{key}"]).fetchall()]

    def code(value):
        return value.split(":", 1)[1] if value else None

    contributors = []
    for dep, label, amount, cust, name, residency, counterparty, dtype, currency, provenance, source in rows:
        customer = code(cust)
        contributors.append({
            "deposit_id": code(dep), "deposit": label, "amount": round(float(amount), 6), "customer_id": customer,
            "customer": mask_name(customer) if mask else name, "residency": code(residency),
            "counterparty_type": code(counterparty), "deposit_type": code(dtype), "currency": code(currency),
            "provenance": provenance, "source": source})
    return {
        "cell_id": key, "report_date": date, "value": figure["value"], "unit": figure["unit"],
        "lineage_total": round(float(total), 6), "matches": round(float(total), 6) == round(figure["value"], 6),
        "contributors": contributors, "governed_by": governed, "metric": figure["metric"],
        "metric_status": figure["metric_status"], "masked": mask, "exceptions": figure["exceptions"],
        "warnings": figure["warnings"], "synthetic": figure["synthetic"],
    }


def write_graph(path: Path = FACTS, report_date: str | None = None, data_dir: Path = SYNTHETIC) -> Path:
    """Save nodes and edges to a DuckDB file (replaced if it exists)."""
    path = Path(path)
    path.unlink(missing_ok=True)
    db = build_graph(report_date, data_dir)
    db.execute(f"ATTACH '{str(path).replace(chr(39), chr(39) * 2)}' AS out")
    db.execute("CREATE TABLE out.nodes AS SELECT * FROM nodes ORDER BY kind, id")
    db.execute("CREATE TABLE out.edges AS SELECT * FROM edges ORDER BY rel, src, dst")
    db.execute("DETACH out")
    return path


if __name__ == "__main__":
    out = write_graph(Path(sys.argv[1]) if len(sys.argv) > 1 else FACTS)
    counts = duckdb.connect(str(out), read_only=True).execute(
        "SELECT (SELECT count(*) FROM nodes), (SELECT count(*) FROM edges)").fetchone()
    print(f"Wrote {relative(out)}: {counts[0]} nodes, {counts[1]} edges")


__all__ = ["build_graph", "get_lineage", "graph", "mask_name", "write_graph"]
