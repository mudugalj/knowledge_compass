"""Connector support matrix used for discovery and preflight."""

from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path


@dataclass(frozen=True)
class Capability:
    extensions: tuple[str, ...]
    label: str
    anchor: str
    access: str = "passages"


CAPABILITIES = {
    "python_code": Capability((".py",), "Python", "symbol and lines", "lineage"),
    "java_code": Capability((".java",), "Java", "symbol and lines", "lineage"),
    "scala_code": Capability((".scala",), "Scala", "symbol and lines", "lineage"),
    "powerpoint": Capability((".pptx", ".pptm", ".ppt"), "PowerPoint", "slide"),
    "pdf_text": Capability((".pdf",), "PDF", "page"),
    "pdf_images": Capability((".pdf",), "PDF", "page and rendered image"),
    "markdown": Capability((".md", ".markdown"), "Markdown", "heading and lines"),
    "excel": Capability((".xlsx", ".xlsm"), "Excel", "sheet and populated row range"),
    "csv_small": Capability((".csv",), "CSV", "row or calculation", "query"),
    "csv_large": Capability((".csv",), "CSV", "row or calculation", "query"),
    "excel_data": Capability((".xlsx", ".xlsm"), "Excel", "worksheet and row", "query"),
    "json": Capability((".json", ".jsonl", ".ndjson"), "JSON", "record", "query"),
    "sql_table": Capability((".csv", ".xlsx", ".xlsm", ".json", ".jsonl", ".ndjson", ".xml", ".xsd"), "Table", "import and row or calculation", "query"),
    "xml": Capability((".xml", ".xsd"), "XML / XSD", "element path", "query"),
    "sqlite": Capability((".sqlite", ".sqlite3", ".db"), "SQLite", "table", "schema"),
    "duckdb": Capability((".duckdb",), "DuckDB", "table", "schema"),
    "mysql": Capability((), "MySQL", "table", "schema"),
    "sql_big": Capability((".parquet", ".csv", ".xlsx", ".xlsm", ".xml"), "Big data", "table and SQL", "sql"),
    "table_text": Capability((".csv", ".xlsx", ".xlsm", ".json", ".jsonl", ".ndjson", ".xml", ".xsd"), "Table rows", "sheet and row range"),
}
CSV_LARGE_THRESHOLD = 1_000_000  # Kept for existing imports. Every CSV uses SQL.
CSV = {"csv_small", "csv_large"}
DATA = {k for k, v in CAPABILITIES.items() if v.access == "query"}
BIG = {"sql_big"}  # queried with text-to-SQL, never indexed
NATIVE = {k for k, v in CAPABILITIES.items() if v.access in {"lineage", "schema"}}


def is_table(source):
    if source["connector"] == "table_text":  # a text copy of a table is searched like any document
        return False
    return bool(source.get("binding")) or source["connector"] in DATA


def is_document(source):
    return not is_table(source) and source["connector"] not in NATIVE | BIG


def needs_import(source):
    return source["connector"] in DATA - CSV and not source.get("binding")


def file_size(size):
    if size is None:
        return "—"
    for suffix, factor in (("GB", 10**9), ("MB", 10**6), ("KB", 10**3)):
        if size >= factor:
            return f"{size / factor:,.2f} {suffix}"
    return f"{size:,} B"


@lru_cache(maxsize=256)
def _many_rows(path, identity, limit):
    # Compressed workbooks can be small despite tens of thousands of records.
    from contextlib import closing
    import openpyxl
    count = 0
    with closing(openpyxl.load_workbook(path, read_only=True, data_only=True)) as wb:
        for sheet in wb.worksheets:
            if sheet.max_row is None:
                sheet.calculate_dimension(force=True)
            count += sheet.max_row or 0
            if count >= limit:
                return True
    return False


def large_workbook(path):
    stat = path.stat()
    if stat.st_size >= int(os.getenv("RAG_EXCEL_DATA_BYTES", "1000000")):
        return True
    identity = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return _many_rows(Path(path), identity, int(os.getenv("RAG_EXCEL_DATA_ROWS", "10000")))


def detect(path, pdf="pdf_images"):
    extension = path.suffix.lower()
    if extension == ".pdf":
        return pdf, "PDF"
    if extension == ".csv":
        return "csv_large", "CSV"
    if extension in {".xlsx", ".xlsm"}:
        return ("excel_data" if large_workbook(path) else "excel"), "Excel"
    for name, info in CAPABILITIES.items():
        if name != "sql_table" and extension in info.extensions:
            return name, info.label
    return None


def check_size(path, connector):
    if CAPABILITIES[connector].access == "passages":
        limit = int(os.getenv("RAG_MAX_DOCUMENT_MB", "0"))
        if limit and path.stat().st_size > limit * 1000000:
            raise ValueError(f"{path.name} exceeds the configured {limit} MB document limit. Split it or import data as a table.")
