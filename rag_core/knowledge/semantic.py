"""Layer 3, semantic layer: how is the number calculated?

get_cell_value never takes SQL from a person or a model. It reads the cell's filters from the cell map, the metric
from the registry (metrics.yaml), builds the SQL from those two, and DuckDB runs it over the bank tables (synthetic
CSVs in development). Guards, in order:

- a deposit with no customer record, or no FX rate for its currency and date, raises an error (never dropped);
- a customer with a missing or unknown residency goes to an exception list (never defaulted);
- a metric that is not certified runs only on data marked synthetic, and the result says so.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import re

import duckdb

from .common import (METRICS, SYNTHETIC, DataQualityError, FxRateMissing, KnowledgeError, MetricNotCertified,
                     NotMapped, cell_id, read_yaml, relative, split_cell_id)

TYPES = {"balance": "DECIMAL(18,2)", "rate_to_sgd": "DECIMAL(18,8)", "report_date": "DATE", "rate_date": "DATE"}
STATUSES = ("draft", "reviewed", "certified")


def registry() -> dict:
    return read_yaml(METRICS)


def cell_map(report: str) -> dict | None:
    return registry().get("cell_maps", {}).get(report)


def metric_definition(name: str) -> dict:
    metric = registry().get("metrics", {}).get(name)
    if not metric:
        raise KnowledgeError(f"No metric '{name}' in the registry ({relative(METRICS)}).")
    if metric.get("status") not in STATUSES:
        raise KnowledgeError(f"Metric '{name}' has status '{metric.get('status')}'; expected one of {', '.join(STATUSES)}.")
    return {"name": name, **metric}


def cell_filters(report: str, cell: str) -> dict:
    """The filters a cell stands for: {'deposit_type': 'FIXED', 'counterparty_type': 'NATURAL_PERSON',
    'residency': 'RESIDENT', 'currency': None}. currency None means every currency."""
    from .taxonomy import by_address, dimensions  # local import: taxonomy imports nothing from here
    mapping = cell_map(report)
    if not mapping:
        raise NotMapped(f"Form {report} has no cell map yet. [TODO] add one to {relative(METRICS)}.")
    row = by_address(report, cell)
    if row is None:
        raise KnowledgeError(f"No cell {cell_id(report, cell)} in the taxonomy.")
    dims = dimensions(row)
    parts = [mapping.get("rows", {}).get(dims.get("Bk_Deposits")),
             mapping.get("columns", {}).get(row.get("xml_element")),
             mapping.get("tables", {}).get("residency", {}).get(dims.get("Bk_Residency")),
             mapping.get("tables", {}).get("currency", {}).get(dims.get("Bk_OtherCurrencies"))]
    names = ("row", "column", "residency table", "currency table")
    for name, part in zip(names, parts):
        if not isinstance(part, dict):
            raise NotMapped(f"{cell_id(report, cell)}: the {name} is not mapped to bank data "
                            f"({part or 'missing'}). [TODO] in {relative(METRICS)}.")
    filters = {}
    for part in parts:
        filters.update(part)
    return filters


def _manifest(data_dir: Path) -> dict:
    path = Path(data_dir) / "manifest.yaml"
    if not path.exists():
        raise KnowledgeError(f"No manifest.yaml in {data_dir}: say which tables it holds and whether it is synthetic.")
    return read_yaml(path)


def connect(data_dir: Path = SYNTHETIC) -> tuple[duckdb.DuckDBPyConnection, dict]:
    """Load the bank tables named in the manifest into an in-memory DuckDB. Blank text becomes NULL."""
    data_dir = Path(data_dir)
    manifest = _manifest(data_dir)
    db = duckdb.connect()
    for name, file in (manifest.get("tables") or {}).items():
        path = data_dir / file
        header = db.execute("SELECT * FROM read_csv(?, header=true, all_varchar=true) LIMIT 0", [str(path)]).description
        columns = []
        for column, *_ in header:
            text = f'NULLIF(trim("{column}"), \'\')'
            columns.append(f'CAST({text} AS {TYPES[column]}) AS "{column}"' if column in TYPES else f'{text} AS "{column}"')
        literal = str(path).replace("'", "''")
        db.execute(f'CREATE TABLE "{name}" AS SELECT {", ".join(columns)} '
                   f"FROM read_csv('{literal}', header=true, all_varchar=true)")
    return db, manifest


def _alias(join: str) -> tuple[str, str, str]:
    """'fx_rates fx ON fx.currency = d.currency' -> ('fx_rates', 'fx', 'fx.currency')"""
    match = re.match(r"\s*(\w+)\s+(\w+)\s+ON\s+(.+)$", join, re.I | re.S)
    if not match:
        raise KnowledgeError(f"Join '{join}' must read 'table alias ON condition'.")
    table, alias, condition = match.groups()
    key = re.search(rf"\b{alias}\.(\w+)", condition)
    return table, alias, f"{alias}.{key[1]}" if key else f"{alias}.*"


def _where(metric: dict, filters: dict, report_date: str, skip=()) -> tuple[list[str], list]:
    dims = metric["dimensions"]
    clauses, params = [f"{dims['report_date']} = CAST(? AS DATE)"], [report_date]
    for key, value in filters.items():
        if key in skip or value is None:
            continue
        if key not in dims:
            raise KnowledgeError(f"Metric {metric['name']} has no dimension '{key}' for this cell's filters.")
        clauses.append(f"{dims[key]} = ?")
        params.append(value)
    return clauses, params


def build_sql(metric: dict, filters: dict, report_date: str, select: str | None = None) -> tuple[str, list]:
    """SQL and parameters for one cell, built only from the registry entry and the cell's filters."""
    joins = "\n".join(f"JOIN {j}" for j in metric["joins"])
    clauses, params = _where(metric, filters, report_date)
    select = select or f"{metric['expression']} AS cell_value"
    return f"SELECT {select}\nFROM {metric['base_table']}\n{joins}\nWHERE " + "\n  AND ".join(clauses), params


def display(sql: str, params: list) -> str:
    """The SQL with its parameters written in, for people to read. The query itself runs with parameters."""
    out = sql
    for value in params:
        out = out.replace("?", "'" + str(value).replace("'", "''") + "'", 1)
    return out


def _check_references(db, metric: dict, report_date: str) -> None:
    date, record = metric["dimensions"]["report_date"], metric["record_keys"]["deposit"]
    currency = metric["dimensions"].get("currency", "NULL")
    checks = metric.get("checks", {})
    for join in metric["joins"]:
        table, alias, key = _alias(join)
        is_fx = table == "fx_rates"
        if (is_fx and not checks.get("fx_rate_required", True)) or (not is_fx and not checks.get("customer_required", True)):
            continue
        missing = db.execute(f"SELECT {record}, {currency} FROM {metric['base_table']} "
                             f"LEFT JOIN {join} WHERE {date} = CAST(? AS DATE) AND {key} IS NULL "
                             f"ORDER BY 1", [report_date]).fetchall()
        if not missing:
            continue
        ids = ", ".join(f"{d} ({c})" if is_fx else str(d) for d, c in missing)
        if is_fx:
            raise FxRateMissing(f"No FX rate on {report_date} for deposits {ids}. Add the rate; rows are never dropped.")
        raise DataQualityError(f"Deposits {ids} have no matching row in {table} on {report_date}.")


def _exceptions(db, metric: dict, filters: dict, report_date: str) -> list[dict]:
    """Records that match the cell except that their residency is missing or unknown: listed, never defaulted."""
    allowed = metric.get("checks", {}).get("residency_values") or []
    if "residency" not in filters or not allowed:
        return []
    residency = metric["dimensions"]["residency"]
    clauses, params = _where(metric, filters, report_date, skip=("residency",))
    marks = ", ".join("?" for _ in allowed)
    keys = metric["record_keys"]
    sql = (f"SELECT {keys['deposit']}, {keys['customer']}, {residency}\nFROM {metric['base_table']}\n"
           + "\n".join(f"JOIN {j}" for j in metric["joins"]) + "\nWHERE " + "\n  AND ".join(clauses)
           + f"\n  AND ({residency} IS NULL OR {residency} NOT IN ({marks}))\nORDER BY 1")
    rows = db.execute(sql, params + list(allowed)).fetchall()
    return [{"deposit_id": d, "customer_id": c, "residency": r,
             "reason": "residency missing" if r is None else f"residency '{r}' is not one of {', '.join(allowed)}"}
            for d, c, r in rows]


def _number(value) -> float:
    if value is None:
        return 0.0
    return float(Decimal(value)) if isinstance(value, Decimal) else float(value)


def resolve(cell: str, report_date: str | None, metric: str | None, data_dir: Path):
    parts = split_cell_id(cell)
    if not parts:
        raise KnowledgeError(f"'{cell}' is not a cell address. Use the form code and cell, e.g. B2_2_I!J9.")
    report, address = parts
    filters = cell_filters(report, address)
    definition = metric_definition(metric or cell_map(report)["metric"])
    db, manifest = connect(data_dir)
    synthetic = bool(manifest.get("synthetic"))
    if definition["status"] != "certified" and not synthetic:
        raise MetricNotCertified(f"Metric {definition['name']} is {definition['status']}, not certified. It may run on "
                                 "synthetic data only; a reported figure needs a certified metric.")
    if report_date is None:
        dates = manifest.get("report_dates") or []
        if not dates:
            raise KnowledgeError("Give a report date: the data names none.")
        report_date = str(dates[-1])
    return cell_id(report, address), filters, definition, db, manifest, synthetic, str(report_date)


def get_cell_value(cell: str, report_date: str | None = None, *, metric: str | None = None,
                   data_dir: Path = SYNTHETIC) -> dict:
    """The figure for one cell, computed by DuckDB from the registered metric. Returns value, SQL and metric status."""
    key, filters, definition, db, manifest, synthetic, report_date = resolve(cell, report_date, metric, data_dir)
    _check_references(db, definition, report_date)
    exceptions = _exceptions(db, definition, filters, report_date)
    sql, params = build_sql(definition, filters, report_date)
    value = db.execute(sql, params).fetchone()[0]
    count_sql, _ = build_sql(definition, filters, report_date, select="COUNT(*) AS contributing_records")
    records = db.execute(count_sql, params).fetchone()[0]
    certified = definition["status"] == "certified"
    warnings = []
    if not certified:
        warnings.append(f"Metric status is {definition['status']}, not certified: allowed only because the data is "
                        "synthetic. Not for a reported figure.")
    if definition.get("known_wrong"):
        warnings.append("This metric is a KNOWN WRONG variant kept as a negative test. Do not use its figure.")
    if exceptions:
        warnings.append(f"{len(exceptions)} record(s) are on the exception list and not included: the figure is "
                        "incomplete until they are resolved.")
    return {
        "cell_id": key, "report_date": report_date, "value": _number(value), "unit": definition.get("unit"),
        "metric": definition["name"], "metric_status": definition["status"], "metric_version": definition.get("version"),
        "metric_owner": definition.get("owner"), "certified": certified, "known_wrong": bool(definition.get("known_wrong")),
        "synthetic": synthetic, "filters": filters, "sql": sql, "params": [str(p) for p in params],
        "sql_display": display(sql, params), "contributing_records": records, "exceptions": exceptions,
        "complete": not exceptions, "warnings": warnings, "data_dir": relative(Path(data_dir)),
        "rounding": definition.get("rounding", ""),
    }


def verify(cell: str, report_date: str | None = None, *, metric: str | None = None, data_dir: Path = SYNTHETIC,
           expected: Path | None = None) -> dict:
    """Compare a computed figure with the agreed expected result (expected.yaml beside the data)."""
    result = get_cell_value(cell, report_date, metric=metric, data_dir=data_dir)
    agreed = read_yaml(Path(expected or Path(data_dir) / "expected.yaml"))
    target = (agreed.get("cells") or {}).get(result["cell_id"])
    if target is None:
        return {**result, "expected": None, "matches": None}
    return {**result, "expected": float(target["value"]),
            "matches": round(result["value"], 6) == round(float(target["value"]), 6)}


__all__ = ["build_sql", "cell_filters", "cell_map", "connect", "display", "get_cell_value", "metric_definition",
           "registry", "verify"]
