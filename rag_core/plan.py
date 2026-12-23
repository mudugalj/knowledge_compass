"""What the build does with each file, in plain words, for the live table on the Sources page.

One `PlanRow` per member of a dataset: its format, where it goes (chunks for meaning, a table for lookups,
DuckDB for large data) and the technique used. The rows only describe; the work happens in ingest.
"""

from dataclasses import dataclass
from pathlib import Path

CHUNKS = "Chunks · searched by meaning"
TABLE = "Table · exact lookups"
DATABASE = "Database · text-to-SQL"

FORMATS = {".pdf": "PDF", ".md": "Markdown", ".markdown": "Markdown", ".pptx": "PowerPoint", ".ppt": "PowerPoint",
           ".pptm": "PowerPoint", ".xlsx": "Excel", ".xlsm": "Excel", ".csv": "CSV", ".parquet": "Parquet"}

# What the chunker does, by the core strategy in use. All strategies add the hidden title/type/period prefix.
CORE = {"fixed": "page by page, split into 1,400-character pieces with 250 overlap",
        "structure": "split at headings and paragraphs",
        "hierarchical": "small pieces for search, their section kept as context",
        "semantic": "split at sentence boundaries by meaning"}

BY_CONNECTOR = {"markdown": "one section per heading, long ones split", "powerpoint": "one slide at a time, long ones split"}


@dataclass
class PlanRow:
    label: str
    format: str
    goes_to: str
    technique: str
    progress: float = 0.0
    passages: int | None = None
    status: str = "waiting"
    chunking: str = ""  # the strategy for rows that are chunked, e.g. "fixed+metadata"; empty otherwise


def file_format(label: str) -> str:
    return FORMATS.get(Path(label.removesuffix(" (rows)")).suffix.lower(), "Other")


def chunk_technique(connector: str, strategy: str) -> str:
    core, _, extra = strategy.partition("+")
    prefix = "with a hidden title, type and period" if extra == "metadata" else "plain"
    if connector == "table_text":
        return f"one sentence per row range · {prefix}"
    how = BY_CONNECTOR.get(connector) or CORE.get(core, core)
    return f"{how} · {prefix}"


def describe(member: dict, strategy: str, kind: str = "") -> PlanRow:
    """Plan row for one dataset member. `kind` is "db", "table" or "chunk"; leave empty to infer it."""
    label, connector = member["label"], member["connector"]
    if kind == "db" or connector == "sql_big":
        tables = len(member.get("tables", []))
        what = f"{tables} tables" if tables > 1 else "schema, 3 sample rows, row count"
        return PlanRow(label, file_format(label), DATABASE, f"not chunked · model sees {what} and the glossary")
    if kind == "table" or member.get("binding") or connector in {"excel_data", "csv_small", "csv_large", "sql_table"}:
        return PlanRow(label, file_format(label), TABLE, "loaded as a table, no chunking")
    return PlanRow(label, file_format(label), CHUNKS, chunk_technique(connector, strategy), chunking=strategy)
