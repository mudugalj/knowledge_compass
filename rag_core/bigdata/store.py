"""Make a file queryable in DuckDB. Originals are never changed; converted copies go to `out`."""

import csv
import re
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import duckdb

GLOSSARY_SUFFIXES = (".glossary.md", ".glossary.txt", ".glossary.csv")


@dataclass(frozen=True)
class BigTable:
    name: str  # the SQL name
    file: str  # a CSV or Parquet file DuckDB reads
    source: str  # the original file the user pointed to


def table_name(stem: str, sheet: str = "") -> str:
    name = re.sub(r"\W+", "_", f"{stem}_{sheet}" if sheet else stem).strip("_").lower()
    return name if name and not name[0].isdigit() else f"t_{name}"


def _xml_to_csv(path: Path, out: Path) -> Path:
    """Stream every leaf element to a CSV row: path, element, value. Works for files too big to parse whole."""
    from defusedxml.ElementTree import iterparse
    target = out / f"{path.stem}.csv"
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["xml_path", "element", "value"])
        stack: list[str] = []
        for event, node in iterparse(path, events=("start", "end")):
            if event == "start":
                stack.append(node.tag)
                continue
            text = (node.text or "").strip()
            if text and len(node) == 0:
                writer.writerow(["/".join(stack), node.tag, text])
            stack.pop()
            node.clear()
    return target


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


def prepare(path: Path, out: Path) -> list[BigTable]:
    """One BigTable per CSV, Parquet file or worksheet."""
    out.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        return [BigTable(table_name(path.stem, sheet), str(file), str(path)) for sheet, file in _sheets_to_csv(path, out)]
    if suffix in {".xml"}:
        return [BigTable(table_name(path.stem), str(_xml_to_csv(path, out)), str(path))]
    if suffix in {".csv", ".parquet"}:
        return [BigTable(table_name(path.stem), str(path), str(path))]
    raise ValueError(f"{path.name} cannot be loaded as a table. Supported: CSV, Excel, XML and Parquet.")


def glossary_for(path: Path) -> str:
    """Business meaning of the columns. Looks next to the file: `<name>.glossary.md|txt|csv`, then `glossary.md`."""
    for candidate in [path.with_name(path.stem + suffix) for suffix in GLOSSARY_SUFFIXES] + [path.with_name("glossary.md")]:
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace")[:6000]
    return ""


def connect(tables: list[BigTable]) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB with one view per table. Nothing is written back to the files."""
    db = duckdb.connect()
    for table in tables:
        reader = "read_parquet" if table.file.endswith(".parquet") else "read_csv_auto"
        escaped = table.file.replace("'", "''")
        db.execute(f'CREATE VIEW "{table.name}" AS SELECT * FROM {reader}(\'{escaped}\')')
    return db
