"""Read selected CSV files in place with DuckDB. No row embeddings or generated SQL."""

from pathlib import Path
import csv
import glob
import re

from .database import quote_identifier
from ..tables.plans import TableQuery, decimal_query, operation_for, validate


OPERATIONS = {"rows": "Matching rows", "count": "Row count", "sum": "Sum",
              "avg": "Average", "min": "Minimum", "max": "Maximum"}


CSVQuery = TableQuery  # Backwards-compatible name for existing CLI and app imports.


def headers(path: Path) -> list[str]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            names = next(csv.reader(stream, strict=True), [])
    except (csv.Error, UnicodeError) as exc:
        raise ValueError(f"Cannot parse {path.name}. Clean up the CSV, save as UTF-8 and re-upload it.") from exc
    if not names or not all(names) or len(set(n.casefold() for n in names)) != len(names):
        raise ValueError(f"{path.name} needs unique, nonempty CSV column names. Clean up the file and re-upload it.")
    return names


def infer_lookup(question: str, names: list[str]) -> CSVQuery | None:
    """Recognize explicit key=value pairs and common report/cell references."""
    conditions = {}
    for name in names:
        key = re.escape(name).replace("_", "[ _]")
        match = re.search(rf'(?i)(?<!\w){key}\s*[:=]\s*(?:"([^"]+)"|([\w.-]+))', question)
        if not match and name.casefold() in {"report", "cell", "id", "code", "year", "account", "period"}:
            match = re.search(rf"(?i)\b{key}\s+([A-Za-z]*\d[\w.-]*)", question)
        if not match:
            match = re.search(rf'(?i)(?<!\w){key}\s+(?:is|equals)\s+(?:"([^"]+)"|([\w.-]+))', question)
        if match:
            conditions[name] = match[1] if match[1] is not None else match[2].rstrip(".")
    explicit = re.findall(r'(?<!\w)([\w.-]+)\s*=', question)
    if explicit and (len(explicit) != len({k.casefold() for k in explicit}) or
                     any(k.casefold() not in {n.casefold() for n in conditions} for k in explicit)):
        raise ValueError("Check filter column names and supply one exact value per field.")
    operation, column = operation_for(question, names)
    if operation != "rows":
        filters = re.findall(r'(?<!\w)([\w.-]+)\s*=', question)
        mismatched = {f.casefold() for f in filters} - {key.casefold() for key in conditions}
        if mismatched or len(set(filters)) < len(filters) or re.search(r"(?i)\bor\b|[<>!]=?", question):
            raise ValueError("Ambiguous calculation scope. Choose exact filters in the calculation panel.")
    if conditions or operation != "rows":
        if operation != "rows" and not conditions and re.search(r"(?i)\b(where|for|matching|with|during|between)\b", question):
            raise ValueError("Specify the scope as column=value or select an explicit calculation.")
        return CSVQuery(operation, column, conditions)
    return None


def _query(connection, path, plan, names, limit):
    """Only allow listed operations and real column identifiers. Bind all data values."""
    validate(plan, names, OPERATIONS, limit)
    if glob.has_magic(str(path)):
        raise ValueError("Choose a single CSV path without wildcard characters.")

    # One-based logical CSV record numbers include the header at record 1.
    ordinal = "_rag_record"
    while ordinal in {n.casefold() for n in names}:
        ordinal += "_"
    sql = (f"WITH data AS (SELECT row_number() OVER () + 1 AS {ordinal}, * "
           "FROM read_csv(?, header=true, delim=',', all_varchar=true, parallel=false)) ")
    where = " AND ".join(f"{quote_identifier(k)} = ?" for k in plan.equals) or "TRUE"
    args = [str(path.resolve()), *plan.equals.values()]
    if plan.operation == "rows":
        fields = plan.columns or names
        projection = ", ".join(map(quote_identifier, fields))
        sql += f"SELECT {ordinal}, {projection} FROM data WHERE {where} ORDER BY {ordinal} LIMIT ?"
        matches = connection.execute(sql, [*args, limit]).fetchall()
        return [(f"row={n}", "; ".join(f"{k}={v}" for k, v in zip(fields, row)))
                for n, *row in matches]

    if plan.operation == "count":
        count = connection.execute(sql + f"SELECT count(*) FROM data WHERE {where}", args).fetchone()[0]
        return [("aggregate=count", f"Row count = {count}")]

    # The common aggregate helper expects its SELECT first, so expose the CTE as a subquery.
    clause = f"FROM ({sql}SELECT * FROM data) AS selected WHERE {where}"
    text = decimal_query(connection, quote_identifier(plan.column), plan.operation, plan.column, clause, args)
    return [(f"aggregate={plan.operation}", text)]


def query_csv(path: Path, plan: CSVQuery, limit=5) -> list[dict]:
    """Generate bounded, citable evidence with the operation and predicates attached."""
    import duckdb

    if not 1 <= limit <= 20:
        raise ValueError("CSV evidence is limited to 1–20 rows.")
    before = path.stat()
    names = headers(path)
    try:
        with duckdb.connect(":memory:") as db:
            matches = _query(db, path, plan, names, limit)
    except duckdb.Error as exc:
        raise ValueError(f"Cannot query {path.name}. Check the filter and numeric column. If the file is invalid, clean it up and re-upload it.") from exc
    after = path.stat()
    if (before.st_ino, before.st_mtime_ns, before.st_size) != (after.st_ino, after.st_mtime_ns, after.st_size):
        raise ValueError(f"{path.name} changed during the query. Ask again.")
    return evidence_rows(path, plan, matches, after.st_mtime_ns)


def evidence_rows(path, plan, matches, mtime_ns):
    """Keep source locations and operation details attached to every result."""
    criteria = ", ".join(f"{k}={v!r}" for k, v in plan.equals.items()) or "all records"
    evidence = []
    for i, (location, text) in enumerate(matches, 1):
        if len(text) > 4000:
            raise ValueError("This data row is too wide. Select fewer output columns.")
        evidence.append({
            "location": location, "page": None, "chunk": i, "part": i, "chunk_id": location,
            "text": f"CSV filter: {criteria}. {text}", "source_type": "csv_large",
            "source_connector": "csv_large", "source_file": path.name,
            "chunking_strategy": "live CSV", "chunking_version": "duckdb-v1",
            "metadata": {"operation": plan.operation, "column": plan.column,
                         "equals": plan.equals, "columns": list(plan.columns), "mtime_ns": mtime_ns},
            "heading_path": [], "semantic": None, "lexical": None, "acronym": None, "score": None,
        })
    return evidence


class CSVConnector:
    name = "csv_large"
    query = staticmethod(query_csv)

    def read_pages(self, path):
        raise ValueError("Large CSVs use query_csv() directly and do not need an index.")
