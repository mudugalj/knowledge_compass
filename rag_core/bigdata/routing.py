"""Decide how a file is searched. One small function, one threshold, easy to change."""

import os
from contextlib import closing
from pathlib import Path

ROW_LIMIT = int(os.getenv("RAG_SQL_ROWS", "100000"))  # above this, rows are data, not text
SQL_ONLY = {".parquet"}  # always data
NARRATE = "narrate"  # chunk and embed
BOTH = "both"  # small table: exact lookups in SQL and open questions over narrated rows
SQL = "sql"  # load into DuckDB, ask with text-to-SQL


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


def route(path: Path, limit: int = ROW_LIMIT) -> str:
    suffix = path.suffix.lower()
    if suffix in SQL_ONLY:
        return SQL
    if suffix in {".xml", ".xsd", ".csv", ".xlsx", ".xlsm", ".json", ".jsonl", ".ndjson"}:
        big = count_rows(path) > limit
        if suffix in {".xml", ".xsd"}:
            return SQL if big else NARRATE
        return SQL if big else BOTH
    return NARRATE
