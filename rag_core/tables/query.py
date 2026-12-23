"""Read imported rows with fixed query shapes, bound predicates and source provenance."""

from contextlib import closing
from decimal import Decimal, InvalidOperation, localcontext
import re
from .plans import TableQuery, decimal_query, numeric_text, validate
from .families import FamilyQuery, describe_families, query_families
from .xsd import SchemaSearch, describe, describe_count, find_members
from pathlib import Path

from ..connectors.csv_large import OPERATIONS, evidence_rows
from ..connectors.database import quote_identifier
from .storage import checksum, connect, table_name


def aggregate(cursor, operation, column):
    """Use decimal arithmetic on bounded batches across all three SQL engines."""
    count = numeric = 0
    result = None
    with localcontext() as ctx:
        ctx.prec = 50
        while batch := cursor.fetchmany(2048):
            for (value,) in batch:
                count += 1
                if value is None or not value.strip():
                    continue
                try:
                    amount = Decimal(value)
                except InvalidOperation as exc:
                    raise ValueError(f"Non-numeric value in {column}. Choose a numeric column.") from exc
                if not re.fullmatch(r"[+-]?[0-9]+(?:[.][0-9]{1,10})?", value.strip()) or not amount.is_finite() or amount.adjusted() >= 28 or amount.as_tuple().exponent < -10:
                    raise ValueError("Use finite decimals with up to 28 integer and 10 fractional digits.")
                numeric += 1
                if result is None:
                    result = amount
                elif operation in ("sum", "avg"):
                    result += amount
                elif operation == "min":
                    result = min(result, amount)
                else:
                    result = max(result, amount)
    display = numeric_text(result, operation, numeric)
    return f"{operation}({column}) = {display}. {count} matching rows, {numeric} numeric values."


def query_cursor(cursor, binding, plan, limit):
    """Use the same whitelist of operations and headers as direct file queries."""
    mysql = binding["engine"] == "mysql"
    quote = "`" if mysql else '"'
    marker = "%s" if mysql else "?"
    names = binding["headers"]

    def field(name):
        if name not in names:
            raise ValueError(f"Unknown column {name!r}.")
        identifier = quote_identifier(name, quote)
        return identifier.replace("%", "%%") if mysql else identifier

    if not isinstance(plan, (SchemaSearch, FamilyQuery)):
        validate(plan, names, OPERATIONS, limit)
    table = quote_identifier(table_name(binding["table"]), quote)
    token = binding["import_id"]
    cursor.execute(f"SELECT count(*) FROM {table} WHERE _rag_import={marker}", (token,))
    if cursor.fetchall()[0][0] != binding["rows"]:
        raise ValueError("Table contents differ from the saved import. Review this source.")
    if isinstance(plan, SchemaSearch):
        return find_members(cursor, binding, plan, limit, table, marker, field)
    if isinstance(plan, FamilyQuery):
        return query_families(cursor, binding, plan, table, marker, field)
    conditions = [f"_rag_import={marker}"]
    for key in plan.equals:
        lhs = f"BINARY {field(key)}" if mysql else field(key)
        conditions.append(f"{lhs}={marker}")
    args = (token, *plan.equals.values())
    clause = f"FROM {table} WHERE " + " AND ".join(conditions)
    if plan.operation == "rows":
        columns = list(plan.columns or names)
        locator = binding.get("locator")
        if locator and locator not in columns:
            columns.insert(0, locator)
        projection = ", ".join(field(col) for col in columns)
        cursor.execute(f"SELECT _rag_row, {projection} {clause} ORDER BY _rag_row LIMIT {marker}", (*args, limit))
        result = []
        for n, *values in cursor.fetchall():
            fields = dict(zip(columns, values))
            location = f"record={n-1}" if locator else f"row={n}"
            if locator:
                fields = {locator: fields.pop(locator), **fields}
            result.append((location, "; ".join(f"{k}={v}" for k, v in fields.items() if v is not None)))
        return result
    if plan.operation == "count":
        cursor.execute(f"SELECT count(*) {clause}", args)
        result = f"Row count = {cursor.fetchall()[0][0]}"
    elif binding["engine"] == "duckdb" and plan.column in binding.get("numeric", {}):
        field_name = quote_identifier(binding["numeric"][plan.column])
        fn = "sum" if plan.operation == "avg" else plan.operation
        total, used, value = cursor.execute(
            f"SELECT count(*), count({field_name}), {fn}({field_name}) {clause}", args
        ).fetchone()
        display = numeric_text(value, plan.operation, used)
        result = f"{plan.operation}({plan.column}) = {display}. {total} matching rows, {used} numeric values."
    elif binding["engine"] == "duckdb":
        result = decimal_query(cursor, field(plan.column), plan.operation, plan.column, clause, args)
    else:
        cursor.execute(f"SELECT {field(plan.column)} {clause}", args)
        result = aggregate(cursor, plan.operation, plan.column)
    return [(f"aggregate={plan.operation}", result)]


def query_table(binding, plan, limit=5):
    path = Path(binding["path"])
    if checksum(path) != binding["digest"]:
        raise ValueError(f"{path.name} changed since import. Load a new table or use the source file.")
    try:
        with connect(binding["engine"], binding["target"]) as db:
            if binding["engine"] == "mysql":
                from pymysql.cursors import SSCursor
                cursor = db.cursor(SSCursor)
            else:
                cursor = db.cursor()
            with closing(cursor):
                matches = query_cursor(cursor, binding, plan, limit)
    except (ValueError, ImportError):
        raise
    except Exception as exc:
        raise ValueError(f"Cannot read {binding['table']}. Check the saved table and read permissions.") from exc
    if checksum(path) != binding["digest"]:
        raise ValueError("The file changed while querying its table. Review the import.")
    schema = isinstance(plan, SchemaSearch)
    families = isinstance(plan, FamilyQuery)
    values = matches
    if families:
        values = [(f"aggregate=family_dimensions;group={plan.code or 'all'}", describe_families(hit))
                  for hit in matches]
    elif schema and plan.count_dimensions:
        values = [("aggregate=schema_dimensions", describe_count(hit)) for hit in matches]
    elif schema:
        values = [(f"record={hit['record']}", describe(hit)) for hit in matches]
    records = evidence_rows(path, TableQuery() if schema or families else plan, values, path.stat().st_mtime_ns)
    for index, row in enumerate(records):
        if families:
            row["metadata"].update(operation="count distinct dimensions by family", family_summary=matches[index])
            row["text"] = values[index][1]
        elif schema and plan.count_dimensions:
            row["metadata"].update(operation="count distinct XSD types", dimension_count=matches[index])
            row["text"] = values[index][1]
        elif schema:
            hit = matches[index]
            row["native_locator"] = hit["path"]
            row["metadata"].update(operation="schema search", schema=hit)
            row["text"] = values[index][1]
        elif binding.get("locator") and plan.operation == "rows":
            row["native_locator"] = row["text"].split(". ", 1)[-1].split("; ", 1)[0]
        row["metadata"].update({k: binding[k] for k in ("engine", "table", "sheet", "import_id", "digest")})
        row["source_connector"] = row["source_type"] = "sql_table"
        for key in ("unit", "period"):
            if binding.get(key):
                row["metadata"][key] = binding[key]
                row["text"] += f" {key.capitalize()} = {binding[key]}."
        row["chunking_strategy"] = "database query"
        row["chunking_version"] = "table-v1"
        if not schema and not families:
            row["text"] = f"Table {binding['table']}. " + row["text"].replace("CSV filter:", "Filter:", 1)
        if binding["sheet"]:
            row["location"] = f"sheet={binding['sheet']};" + row["location"]
    return records
