"""Tables: every CSV, Excel, Parquet or JSON file becomes a DuckDB view that is asked in SQL.

The model writes one query. It must be a single SELECT with no file or system functions, it can only see the views,
and it is retried once with the database's own error. A cell reference (report + cell columns) is looked up directly.
"""

from collections.abc import Callable
from contextlib import closing
import csv
from dataclasses import dataclass, field
import os
from pathlib import Path
import re

import duckdb

from . import tracing
from .answer import pin
from .config import checksum

SQL_ONLY_ROWS = int(os.getenv("RAG_SQL_ROWS", "100000"))  # bigger tables are asked in SQL only, never embedded
READERS = {".parquet": "read_parquet", ".json": "read_json_auto", ".jsonl": "read_json_auto",
           ".ndjson": "read_json_auto"}  # everything else: read_csv_auto


def count_lines(path: Path) -> int:
    with path.open("rb") as handle:
        return sum(block.count(b"\n") for block in iter(lambda: handle.read(1 << 20), b""))


def count_rows(path: Path) -> int:
    """Rows in the largest sheet, without loading the file into memory."""
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        import pyarrow.parquet as pq
        return pq.ParquetFile(path).metadata.num_rows
    if suffix in {".xlsx", ".xlsm"}:
        import openpyxl
        with closing(openpyxl.load_workbook(path, read_only=True)) as book:
            return max((sheet.max_row or 0 for sheet in book.worksheets), default=0)
    return count_lines(path)


GLOSSARY_SUFFIXES = (".glossary.md", ".glossary.txt", ".glossary.csv")


@dataclass(frozen=True)
class BigTable:
    name: str  # the SQL name
    file: str  # a CSV or Parquet file DuckDB reads
    source: str  # the original file the user pointed to


def table_name(stem: str, sheet: str = "") -> str:
    name = re.sub(r"\W+", "_", f"{stem}_{sheet}" if sheet else stem).strip("_").lower()
    return name if name and not name[0].isdigit() else f"t_{name}"


def _sheets_to_csv(path: Path, out: Path) -> list[tuple[str, Path]]:
    import openpyxl
    made = []
    with closing(openpyxl.load_workbook(path, read_only=True, data_only=True)) as book:
        for sheet in book.worksheets:
            target = out / f"{path.stem}__{table_name(sheet.title)}.csv"
            with target.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                count = 0
                for row in sheet.iter_rows(values_only=True):
                    if any(v not in (None, "") for v in row):
                        writer.writerow(["" if v is None else v for v in row])
                        count += 1
            if count > 1:
                made.append((sheet.title, target))
            else:
                target.unlink()
    return made


def glossary_for(path: Path) -> str:
    """Business meaning of the columns. Looks next to the file: `<name>.glossary.md|txt|csv`, then `glossary.md`."""
    for candidate in [path.with_name(path.stem + suffix) for suffix in GLOSSARY_SUFFIXES] + [path.with_name("glossary.md")]:
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace")[:6000]
    return ""


def prepare(path: Path, out: Path) -> list[BigTable]:
    """One table per file or worksheet. Raises ValueError when DuckDB cannot read it."""
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        out.mkdir(parents=True, exist_ok=True)
        tables = [BigTable(table_name(path.stem, sheet), str(file), str(path)) for sheet, file in _sheets_to_csv(path, out)]
        if not tables:
            raise ValueError(f"{path.name} has no worksheet with a header and rows.")
    elif suffix in {".csv", ".tsv", *READERS}:
        tables = [BigTable(table_name(path.stem), str(path), str(path))]
    else:
        raise ValueError(f"{path.name} cannot be loaded as a table. Supported: CSV, TSV, Excel, JSON and Parquet.")
    try:
        with closing(connect(tables)):
            return tables
    except duckdb.Error as exc:
        raise ValueError(f"{path.name}: {str(exc).splitlines()[0]}") from exc


def connect(tables: list[BigTable]) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB with one view per table. Nothing is written back to the files."""
    db = duckdb.connect()
    for table in tables:
        reader = READERS.get(Path(table.file).suffix.lower(), "read_csv_auto")
        escaped = table.file.replace("'", "''")
        db.execute(f'CREATE VIEW "{table.name}" AS SELECT * FROM {reader}(\'{escaped}\')')
    return db


# ---- question to SQL -------------------------------------------------------------------------------------------------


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


def describe_tables(db: duckdb.DuckDBPyConnection, tables: list[str], samples: int = 3) -> str:
    parts = []
    for name in tables:
        columns = db.execute(f'DESCRIBE "{name}"').fetchall()
        count = db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
        head = db.execute(f'SELECT * FROM "{name}" LIMIT {samples}').fetchall()
        cols = ", ".join(f'"{c[0]}" {c[1]}' for c in columns)
        parts.append(f'Table "{name}" ({count:,} rows): {cols}\nExample rows: {head}')
    return "\n\n".join(parts)


def sql_prompt(question: str, schema: str, glossary: str, error: str = "", previous: str = "") -> str:
    retry = f"\nYour previous query was:\n{previous}\nIt failed with: {error}\nFix it.\n" if error else ""
    return (
        "You write one DuckDB SQL query that answers the question. Use only the tables and columns below. "
        f"Return a single SELECT inside a ```sql block and nothing else. Only {MAX_ROWS} rows can be shown: add LIMIT "
        "only when the question asks for a top or sample. For 'which reports, items or types' questions return one "
        "row per group, using GROUP BY with count and string_agg, so the whole list fits. For a total or an average of "
        "numbers use SUM or AVG; string_agg is only for listing text. Treat a multi-word business "
        "term as one term: never match its words separately, follow the glossary spelling, and put brackets around "
        "OR conditions. Double-quote identifiers. Return only values stored in the tables: never type facts, dates or "
        "descriptions into the query yourself. Reply NONE instead of SQL only if NO part of the question can be answered from the tables. Match text values exactly as shown in the example rows. "
        "If the question has several parts, answer all of them in ONE query, for example one scalar subquery per part. "
        "Tables may be joined on columns that carry the same meaning, as the glossary describes.\n\n"
        f"{schema}\n\n" + (f"Business glossary:\n{glossary}\n\n" if glossary else "") +
        f"{retry}Question: {question}\n")


def run_sql(db: duckdb.DuckDBPyConnection, sql: str) -> SqlResult:
    # A LIMIT at or above the cap would hide that rows were dropped, so fetch one extra row ourselves instead.
    cap = CAP.search(sql)
    if cap and int(cap[1]) >= MAX_ROWS:
        sql = sql[:cap.start()]
    cursor = db.execute(check(sql))
    rows = cursor.fetchmany(MAX_ROWS + 1)
    return SqlResult(sql, [d[0] for d in cursor.description], rows[:MAX_ROWS], len(rows) > MAX_ROWS)


def ask(question: str, db: duckdb.DuckDBPyConnection, tables: list[str], complete: Complete, glossary: str = "") -> SqlResult:
    """Generate, validate and run. One retry that shows the model its error."""
    schema = describe_tables(db, tables)
    sql, error = "", ""
    for attempt in range(2):
        with tracing.span("sql.write", "model", attempt=attempt + 1, tables=tables, retry_error=error) as step:
            reply = complete(sql_prompt(question, schema, glossary, error, sql))
            step.set(reply=reply)
        if reply.strip().strip("`.").upper() == "NONE":
            return SqlResult("")  # the tables do not hold this; let the documents answer
        sql = extract_sql(reply)
        if sql and not re.search(r"\bfrom\b", re.sub(r"'[^']*'", "''", sql), re.I):
            return SqlResult("")  # a query that reads no table can only repeat what the model typed
        with tracing.span("sql.run", "store", sql=sql) as step:
            try:
                result = run_sql(db, sql)
                step.set(rows=len(result.rows), truncated=result.truncated, columns=result.columns)
                return result
            except (ValueError, duckdb.Error) as exc:
                error = str(exc).splitlines()[0]
                step.set(failed=error, skipped=True)
    return SqlResult(sql, error=error)


# ---- one file (or several joined) as a source of evidence ------------------------------------------------------------


MIN_WORD = 4  # shorter words are too common to show that a question is about this data
GENERIC = {"id", "name", "date", "type", "status", "value", "description", "notes", "count", "total", "year", "month", "code"}
MAX_JOINED_TABLES = 8  # the prompt lists every table, so the joined set stays small
MAX_DATASETS_QUERIED = 3  # one SQL query per dataset; each is a model call


def words(text: str) -> set[str]:
    found = {w for w in re.findall(r"[a-z0-9]+", text.casefold().replace("_", " ")) if len(w) >= MIN_WORD}
    return found | {w[:-1] for w in found if w.endswith("s") and len(w) > MIN_WORD}  # incident matches incidents


class BigSource:
    def __init__(self, member: dict):
        self.label = member["label"]
        self.dataset = member.get("dataset", "")  # set when searched as part of a workspace
        self.path = Path(member["path"])
        self.tables = [BigTable(**t) for t in member["tables"]]
        # Read the file as it is now; the saved dataset's copy is only a fallback.
        self.glossary = glossary_for(self.path) or member.get("glossary", "")

    def columns(self) -> set[str]:
        """Lower-cased column names, minus the generic ones that say nothing about how files link."""
        db = connect(self.tables)
        names = {c[0].casefold() for t in self.tables for c in db.execute(f'DESCRIBE "{t.name}"').fetchall()}
        return names - GENERIC

    @classmethod
    def joined(cls, sources: list["BigSource"]) -> "BigSource":
        """One source over the tables of several files, so a single query can join them."""
        if len(sources) == 1:
            return sources[0]
        seen, tables, notes = set(), [], []
        for source in sources:
            tables += [t for t in source.tables if t.name not in seen and not seen.add(t.name)]
            if source.glossary and source.glossary not in notes:  # a project glossary is shared by every file next to it
                notes.append(source.glossary)
        merged = cls({"label": " + ".join(s.label for s in sources)[:120], "path": str(sources[0].path),
                      "tables": [vars(t) for t in tables], "dataset": sources[0].dataset})
        merged.glossary = "\n\n".join(notes)
        return merged

    def vocabulary(self) -> set[str]:
        """Words that identify this data: table and column names, and the glossary terms."""
        db = connect(self.tables)
        found = set()
        for table in self.tables:
            found |= words(table.name)
            for column in db.execute(f'DESCRIBE "{table.name}"').fetchall():
                found |= words(column[0])
        return found | words(self.glossary)

    def score(self, question: str) -> int:
        return len(words(question) & self.vocabulary())

    def relevant(self, question: str) -> bool:
        return self.score(question) > 0

    def evidence(self, question: str, complete: Complete) -> list[dict]:
        """Run text-to-SQL and return it as evidence. No result means no evidence, never an error."""
        db = connect(self.tables)
        result = ask(question, db, [t.name for t in self.tables], complete, self.glossary)
        if result.error or not result.rows:
            return []
        # A short label the answer model can copy. Name only the tables the query used.
        used = [t.name for t in self.tables if re.search(rf"\b{re.escape(t.name)}\b", result.sql)]
        label = f"Data tables {', '.join(used)}" if len(self.tables) > 1 and used else self.label
        if len(self.tables) > 1 and used and self.dataset:
            label = f"{self.dataset}/{label}"
        row = {
            "location": f"{label}::sql", "local_location": "sql", "page": None, "chunk": 1, "part": 1, "chunk_id": f"sql:{abs(hash(result.sql))}",
            "text": result.as_text(), "source_type": "sql_table", "source_connector": "sql_table",
            "source_file": label, "source": str(self.path), "revision": checksum(self.path),
            "chunking_strategy": "text-to-SQL", "chunking_version": "sql-v1",
            "metadata": {"operation": "sql", "sql": result.sql, "columns": result.columns, "rows": len(result.rows),
                         "truncated": result.truncated,
                         # The original files behind the tables the query read: their narrated rows are superseded.
                         "files": sorted({t.source for t in self.tables if t.name in used or len(self.tables) == 1})},
            "heading_path": [], "semantic": None, "lexical": None, "acronym": None, "score": 1.0,
        }
        return pin([row], row["revision"])  # gives the row the evidence_id the review step relies on


# ---- exact cell lookup -----------------------------------------------------------------------------------------------


CELL = r"[A-Z]{1,3}[0-9]{1,5}"
MAX_CELLS = 4          # cells answered in one question
MAX_RELATED = 30       # input and dependent cells listed for each
MAX_VALUE = 300
LABELS = ("label", "row_label")
FIELDS = {"report_name": "Report name", "section": "Section", "row_label": "Row label", "column_header": "Column header",
          "label": "Label", "xml_element": "XML element", "xml_path": "XML path", "in_xsd": "Defined in XSD",
          "data_type": "Data type", "dimensions": "Dimensions (codes)", "dimensions_readable": "Dimensions",
          "rule_ids": "Validation rules", "glossary_terms": "Glossary terms", "formula": "Formula"}


def formula_refs(formula: str) -> list[tuple[str, int, int]]:
    """`=SUM(C8:C18)+C19` -> [("C", 8, 18), ("C", 19, 19)]. References to other sheets are skipped."""
    found = []
    for match in re.finditer(r"(?<![A-Z!$_])\$?([A-Z]{1,3})\$?([0-9]+)(?::\$?([A-Z]{1,3})\$?([0-9]+))?", formula.upper()):
        column, start, other, end = match.groups()
        if other and other != column:  # a block across columns: keep its corners
            found += [(column, int(start), int(start)), (other, int(end), int(end))]
        else:
            found.append((column, int(start), int(end or start)))
    return found


def mentions(refs, cell: str) -> bool:
    column, row = re.match(r"([A-Z]+)([0-9]+)", cell).groups()
    return any(c == column and low <= int(row) <= high for c, low, high in refs)


def asked(question: str, reports: set[str]) -> tuple[list[str], list[str]]:
    """Return (report codes, cell addresses) named in the question. Empty cells means it is not a cell question."""
    text = question.upper()
    known = {r.upper(): r for r in reports}
    pairs = re.findall(rf"\b([A-Z][A-Z0-9_]*)\s*[!]\s*({CELL})\b", text)
    named = [code for code, _ in pairs] + re.findall(r"\b(?:REPORT|FORM)\s*[=:]?\s*([A-Z][A-Z0-9_]*)", text)
    cells = [cell for _, cell in pairs]
    for group in re.findall(rf"\bCELLS?\s*[=:]?\s*({CELL}(?:\s*(?:,|AND|&)\s*{CELL})*)", text):
        cells += re.findall(CELL, group)
    tokens = re.findall(r"\b[A-Z][A-Z0-9_]*\b", text)
    named = [n for n in named if n in known]
    if not named and cells:
        named = [t for t in tokens if t in known and t not in cells]
    return [known[n] for n in dict.fromkeys(named)], list(dict.fromkeys(cells))[:MAX_CELLS]


def _cell_tables(sources):
    for source in sources:
        db = connect(source.tables)
        for table in source.tables:
            columns = [c[0] for c in db.execute(f'DESCRIBE "{table.name}"').fetchall()]
            lower = {c.lower(): c for c in columns}
            if "report" in lower and "cell" in lower:
                name = f"{source.dataset}/{table.name}" if source.dataset else table.name
                yield db, table, name, columns, lower


def _show(value) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= MAX_VALUE else text[:MAX_VALUE] + "…"


def cell_evidence(question: str, sources) -> list[dict]:
    if not re.search(rf"\b{CELL}\b", question.upper()):
        return []
    tables = list(_cell_tables(sources))
    if not tables:
        return []
    reports = {str(r[0]) for db, t, _, _, low in tables
               for r in db.execute(f'SELECT DISTINCT "{low["report"]}" FROM "{t.name}"').fetchall() if r[0]}
    named, cells = asked(question, reports)
    if not cells:
        return []
    lines, used = [], []

    def rows_for(db, table, low, report, cell=None):
        sql = f'SELECT * FROM "{table.name}" WHERE upper("{low["report"]}") = upper(?)'
        args = [report]
        if cell:
            sql, args = sql + f' AND upper("{low["cell"]}") = ?', args + [cell]
        cursor = db.execute(sql, args)
        names = [d[0] for d in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    for cell in cells:
        wanted = named or sorted({str(r[0]) for db, t, _, _, low in tables for r in db.execute(
            f'SELECT DISTINCT "{low["report"]}" FROM "{t.name}" WHERE upper("{low["cell"]}") = ?', [cell]).fetchall()})
        if not named and len(wanted) > 1:
            lines.append(f"Cell {cell} exists in {len(wanted)} reports: {', '.join(wanted)}. "
                         "Name the report to see its logic.")
            used += [name for _, _, name, _, _ in tables]
            continue
        for report in wanted:
            found, labels, formulas = [], {}, {}
            for db, table, name, _, low in tables:
                for row in rows_for(db, table, low, report):
                    address = str(row[low["cell"]]).upper()
                    for key in LABELS:
                        if key in low and row[low[key]]:
                            labels.setdefault(address, str(row[low[key]]))
                    if "formula" in low and row[low["formula"]]:
                        formulas[address] = str(row[low["formula"]])
                for row in rows_for(db, table, low, report, cell):
                    used.append(name)
                    # One field per line, with a plain name: a small model misses a field buried in a long line.
                    found.append(f"- From {name}:")
                    found += [f"  - {FIELDS.get(k.lower(), k)}: {_show(v)}" for k, v in row.items()
                              if v not in (None, "") and k.lower() not in ("report", "cell")]
            if not found:
                lines.append(f"Cell {cell} of report {report} was not found in any table.")
                continue
            lines.append(f"Cell {cell} of report {report}")
            lines += found
            if cell in formulas:
                refs = formula_refs(formulas[cell])
                inputs = sorted((a for a in set(labels) | set(formulas) if a != cell and mentions(refs, a)),
                                key=lambda a: (a.rstrip("0123456789"), int(re.search(r"[0-9]+$", a)[0])))
                lines.append(f"Calculated as {formulas[cell]}. Input cells:")
                lines += [f"- {a}: {labels.get(a, 'no label recorded')}"
                          + (f" (itself {formulas[a]})" if a in formulas else "") for a in inputs[:MAX_RELATED]]
                if len(inputs) > MAX_RELATED:
                    lines.append(f"- and {len(inputs) - MAX_RELATED} more input cells")
            else:
                lines.append("No formula is recorded for this cell.")
            users = sorted(a for a, f in formulas.items() if a != cell and mentions(formula_refs(f), cell))
            lines.append("Used by: " + ("; ".join(f"{a} {labels.get(a, '')} {formulas[a]}".replace("  ", " ")
                                                   for a in users[:MAX_RELATED]) or "no formula in this report"))
    if not used:
        return []
    what = ", ".join(cells) + (f" {', '.join(named)}" if named else "")
    label = f"Cell lookup {what}"
    text = "\n".join(lines)
    first = tables[0][1]
    row = {
        "location": f"{label}::cell", "local_location": "cell", "page": None, "chunk": 1, "part": 1,
        "chunk_id": f"cell:{what}", "text": text, "source_type": "sql_table", "source_connector": "sql_table",
        "source_file": label, "source": first.source, "revision": checksum(Path(first.file)),
        "chunking_strategy": "cell lookup", "chunking_version": "cell-v1",
        "metadata": {"operation": "cell lookup", "table": ", ".join(dict.fromkeys(used)),
                     "rows": len(lines)},
        "heading_path": [], "semantic": None, "lexical": None, "acronym": None, "score": 1.0,
    }
    return pin([row], row["revision"])
