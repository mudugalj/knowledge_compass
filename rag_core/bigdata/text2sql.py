"""Question -> one read-only DuckDB query -> rows. The model is injected, so tests need no model.

Safety, in order: only one SELECT/WITH statement, no file or system functions, a hard row limit,
and a failed query is retried once with the database's own error message.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

import duckdb

from .. import tracing

MAX_ROWS = 50
CUT_OFF = f"(first {MAX_ROWS} rows shown; the result is cut off, so lists and counts from it are incomplete)"
CAP = re.compile(r"\s+limit\s+(\d+)\s*$", re.I)
FORBIDDEN = re.compile(r"\b(attach|copy|export|install|load|pragma|set|call|create|insert|update|delete|drop|alter|"
                       r"read_\w+|glob|write_\w+|httpfs)\b", re.I)
Complete = Callable[[str], str]


@dataclass
class SqlResult:
    sql: str
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    error: str = ""

    def as_text(self) -> str:
        if self.error:
            return f"The query could not be run: {self.error}"
        head = "| " + " | ".join(self.columns) + " |\n| " + " | ".join("---" for _ in self.columns) + " |"
        body = "\n".join("| " + " | ".join(format_value(v) for v in row) + " |" for row in self.rows)
        note = f"\n{CUT_OFF}" if self.truncated else ""
        return f"SQL: {self.sql}\n{head}\n{body}{note}" if self.rows else f"SQL: {self.sql}\nNo rows matched."


def split_text(text: str):
    """Undo `SqlResult.as_text`: return (sql, rows as dicts, note) or None if the text is not a SQL result."""
    lines = text.split("\n")
    if not lines[0].startswith("SQL: "):
        return None
    # The query may run over several lines: it ends where the result table's header and ruler begin.
    start = next((i for i in range(1, len(lines) - 1)
                  if lines[i].startswith("| ") and lines[i + 1].startswith("| ---")), None)
    if start is None:
        end = len(lines) - 1 if lines[-1] == "No rows matched." else len(lines)
        return "\n".join(lines[:end])[5:], [], ""
    sql = "\n".join(lines[:start])[5:]
    cells = [[c.strip() for c in line.strip().strip("|").split(" | ")] for line in lines[start:] if line.startswith("|")]
    names, body = cells[0], cells[2:]
    note = lines[-1] if lines[-1].startswith("(first ") else ""
    return sql, [dict(zip(names, row)) for row in body], note


def without_repeated_rows(answer: str, result_texts) -> str:
    """Drop Markdown tables from an answer whose cells all come from a SQL result shown beside it."""
    shown = {str(v).strip().lower() for text in result_texts if (parsed := split_text(text))
             for row in parsed[1] for pair in row.items() for v in pair}
    if not shown:
        return answer
    kept, block = [], []

    def flush():
        cells = [c.strip().lower() for line in block for c in line.strip().strip("|").split("|")
                 if c.strip() and not set(c.strip()) <= set("-: ")]
        if not (cells and all(c in shown for c in cells)):
            kept.extend(block)
        block.clear()

    for line in answer.split("\n"):
        if line.lstrip().startswith("|"):
            block.append(line)
        else:
            flush()
            kept.append(line)
    flush()
    return "\n".join(kept)


def format_value(value) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


def extract_sql(reply: str) -> str:
    """Take the query out of a model reply: fenced block first, otherwise the first SELECT/WITH."""
    block = re.search(r"```(?:sql)?\s*(.*?)```", reply, re.S | re.I)
    text = block.group(1) if block else reply
    start = re.search(r"\b(select|with)\b", text, re.I)
    return text[start.start():].strip().rstrip(";") if start else ""


def check(sql: str) -> str:
    """Return the query if it is safe to run, otherwise raise ValueError with a reason."""
    if not sql:
        raise ValueError("No SQL was produced.")
    bare = re.sub(r"'[^']*'", "''", sql)  # text inside quotes is data, not SQL
    if ";" in bare:
        raise ValueError("Only a single statement is allowed.")
    if not re.match(r"\s*(select|with)\b", sql, re.I):
        raise ValueError("Only SELECT queries are allowed.")
    if FORBIDDEN.search(bare):
        raise ValueError("That query uses a command that is not allowed.")
    return sql


def describe(db: duckdb.DuckDBPyConnection, tables: list[str], samples: int = 3) -> str:
    parts = []
    for name in tables:
        columns = db.execute(f'DESCRIBE "{name}"').fetchall()
        count = db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
        head = db.execute(f'SELECT * FROM "{name}" LIMIT {samples}').fetchall()
        cols = ", ".join(f'"{c[0]}" {c[1]}' for c in columns)
        parts.append(f'Table "{name}" ({count:,} rows): {cols}\nExample rows: {head}')
    return "\n\n".join(parts)


def prompt(question: str, schema: str, glossary: str, error: str = "", previous: str = "") -> str:
    retry = f"\nYour previous query was:\n{previous}\nIt failed with: {error}\nFix it.\n" if error else ""
    return (
        "You write one DuckDB SQL query that answers the question. Use only the tables and columns below. "
        f"Return a single SELECT inside a ```sql block and nothing else. Only {MAX_ROWS} rows can be shown: add LIMIT "
        "only when the question asks for a top or sample. For 'which reports, items or types' questions return one "
        "row per group, using GROUP BY with count and string_agg, so the whole list fits. Treat a multi-word business "
        "term as one term: never match its words separately, follow the glossary spelling, and put brackets around "
        "OR conditions. Double-quote identifiers. Return only values stored in the tables: never type facts, dates or "
        "descriptions into the query yourself. Reply NONE instead of SQL only if NO part of the question can be answered from the tables. Match text values exactly as shown in the example rows. "
        "If the question has several parts, answer all of them in ONE query, for example one scalar subquery per part. "
        "Tables may be joined on columns that carry the same meaning, as the glossary describes.\n\n"
        f"{schema}\n\n" + (f"Business glossary:\n{glossary}\n\n" if glossary else "") +
        f"{retry}Question: {question}\n")


def run(db: duckdb.DuckDBPyConnection, sql: str) -> SqlResult:
    # A LIMIT at or above the cap would hide that rows were dropped, so fetch one extra row ourselves instead.
    cap = CAP.search(sql)
    if cap and int(cap[1]) >= MAX_ROWS:
        sql = sql[:cap.start()]
    cursor = db.execute(check(sql))
    rows = cursor.fetchmany(MAX_ROWS + 1)
    return SqlResult(sql, [d[0] for d in cursor.description], rows[:MAX_ROWS], len(rows) > MAX_ROWS)


def ask(question: str, db: duckdb.DuckDBPyConnection, tables: list[str], complete: Complete, glossary: str = "") -> SqlResult:
    """Generate, validate and run. One retry that shows the model its error."""
    schema = describe(db, tables)
    sql, error = "", ""
    for attempt in range(2):
        with tracing.span("sql.write", "model", attempt=attempt + 1, tables=tables, retry_error=error) as step:
            reply = complete(prompt(question, schema, glossary, error, sql))
            step.set(reply=reply)
        if reply.strip().strip("`.").upper() == "NONE":
            return SqlResult("")  # the tables do not hold this; let the documents answer
        sql = extract_sql(reply)
        if sql and not re.search(r"\bfrom\b", re.sub(r"'[^']*'", "''", sql), re.I):
            return SqlResult("")  # a query that reads no table can only repeat what the model typed
        with tracing.span("sql.run", "store", sql=sql) as step:
            try:
                result = run(db, sql)
                step.set(rows=len(result.rows), truncated=result.truncated, columns=result.columns)
                return result
            except (ValueError, duckdb.Error) as exc:
                error = str(exc).splitlines()[0]
                step.set(failed=error, skipped=True)
    return SqlResult(sql, error=error)
