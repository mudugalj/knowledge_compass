"""Turn any data file into searchable text, one citable row range per page.

The table import answers exact questions (lookups, sums). This connector answers open ones:
rows become short passages so they compete with PDF and Markdown passages in one ranking.
Each page holds whole rows only, so a citation such as "sheet=Revenue;rows=2-9" is exact.
"""

import os
import re
from pathlib import Path

from openpyxl.utils import get_column_letter

from ..narrate import as_pages
from ..tables.bulk import sheet_names
from ..tables.storage import read_rows

NARRATED = {".xsd", ".xml"}
PAGE_CHARS = 1200  # stays under the default chunk size, so one page becomes one chunk
MAX_ROWS = int(os.getenv("RAG_TABLE_TEXT_ROWS", "100000"))  # per sheet; the same size where a file goes to SQL only
TEXT_ONLY_ABOVE = int(os.getenv("RAG_NARRATE_TEXT_ONLY_ROWS", "2000"))  # bigger tables narrate typed text, not every column
SAMPLE_ROWS = 500
MIN_TEXT_CHARS, MIN_TEXT_WORDS = 25, 4


def text_columns(names: list[str], rows: list) -> list[int]:
    """Columns that hold typed, free text: long values made of several words. Ids, dates and numbers are not.

    The first column is always kept as the anchor, so every narrated row can be matched back to its record."""
    keep = {0}
    for index in range(len(names)):
        values = [str(row[index]) for row in rows[:SAMPLE_ROWS] if index < len(row) and isinstance(row[index], str) and row[index].strip()]
        if len(values) < max(5, len(rows[:SAMPLE_ROWS]) // 5):
            continue
        average = sum(len(v) for v in values) / len(values)
        words = sum(len(re.findall(r"[A-Za-z]{2,}", v)) for v in values) / len(values)
        if average >= MIN_TEXT_CHARS and words >= MIN_TEXT_WORDS:
            keep.add(index)
    return sorted(keep)


def chosen_columns(path: Path, names: list[str], rows: list) -> list[int]:
    """Every column for a small table. For a big one: the columns named in `<file>.narrate.txt`, else the typed-text ones."""
    sidecar = path.with_name(path.stem + ".narrate.txt")
    if sidecar.is_file():
        wanted = {w.strip().casefold() for w in re.split(r"[\n,]", sidecar.read_text(encoding="utf-8")) if w.strip()}
        picked = [i for i, name in enumerate(names) if name.casefold() in wanted]
        if picked:
            return sorted({0, *picked})
    if len(rows) <= TEXT_ONLY_ABOVE:
        return list(range(len(names)))
    picked = text_columns(names, rows)
    return picked if len(picked) > 1 else list(range(len(names)))  # no typed text found: keep everything


def render_row(names: list[str], row, number: int) -> str:
    """`row 5: region: APAC; revenue: 1200`. Empty cells are skipped."""
    cells = [f"{name}: {value}" for name, value in zip(names, row) if value not in (None, "")]
    return f"row {number}: " + "; ".join(cells)


def group_rows(lines: list[tuple[int, str]], limit: int = PAGE_CHARS) -> list[list[tuple[int, str]]]:
    """Pack consecutive rows into groups that stay under `limit` characters."""
    groups, current, size = [], [], 0
    for line in lines:
        if current and size + len(line[1]) > limit:
            groups.append(current)
            current, size = [], 0
        current.append(line)
        size += len(line[1]) + 1
    if current:
        groups.append(current)
    return groups


class TextTableConnector:
    name = "table_text"

    def read_pages(self, path: Path) -> list[dict]:
        if path.suffix.lower() in NARRATED:  # schemas and XML mean something: one sentence per item
            return as_pages(path)
        pages = []
        for sheet in sheet_names(path):
            with read_rows(path, sheet) as rows:
                header = next(rows, None) or ()
                names = [str(h) if h not in (None, "") else f"column_{i + 1}" for i, h in enumerate(header)]
                body = [row for _, row in zip(range(MAX_ROWS), rows)]
            columns = chosen_columns(path, names, body)
            narrated = [names[i] for i in columns]
            lines = [(n, render_row(narrated, [row[i] if i < len(row) else None for i in columns], n))
                     for n, row in zip(range(2, MAX_ROWS + 2), body)]
            lines = [(n, text) for n, text in lines if not text.endswith(": ")]
            title = f"{path.name}" + (f" · sheet {sheet}" if sheet else "")
            for group in group_rows(lines):
                first, last = group[0][0], group[-1][0]
                where = f"rows={first}-{last}"
                pages.append({
                    "page": len(pages) + 1,
                    "text": f"{title}\ncolumns: {', '.join(narrated)}\n" + "\n".join(text for _, text in group),
                    "location": f"sheet={sheet};{where}" if sheet else where,
                    "source_type": "table_text",
                    "fields": {"worksheet": sheet, "row_range": f"{first}-{last}",
                               "last_column": get_column_letter(max(1, len(names)))} if sheet
                              else {"row_range": f"{first}-{last}"},
                })
        if not pages:
            raise ValueError(f"{path.name} has no rows to read.")
        return pages

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        return []
