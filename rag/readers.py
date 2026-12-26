"""Turn any file into pages of text with an exact location. To support a new format, add a function and one line in READERS.

A page is {"page", "text", "location", "source_type", "heading_path", "fields"}; the location is what an answer cites.
"""

from contextlib import closing
import csv
from html.parser import HTMLParser
import os
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile

PAGE_CHARS = 1200  # stays under the default chunk size, so one page of rows or lines becomes one passage
MAX_ROWS = int(os.getenv("RAG_TABLE_TEXT_ROWS", "100000"))  # rows narrated per sheet
TEXT_ONLY_ABOVE = int(os.getenv("RAG_NARRATE_TEXT_ONLY_ROWS", "2000"))  # bigger tables narrate typed text, not every column
SAMPLE_ROWS = 500
MIN_TEXT_CHARS, MIN_TEXT_WORDS = 25, 4


def read_pdf(path: Path) -> list[dict]:
    from pypdf import PdfReader
    return [{"page": number, "text": page.extract_text() or "", "source_type": "pdf_text"}
            for number, page in enumerate(PdfReader(str(path), strict=False).pages, start=1)]


# ---- Markdown and Word: one page per heading -------------------------------------------------------------------------


def front_matter(lines: list[str]) -> tuple[dict, int]:
    """Keep scalar fields and lists. Prefix names so they cannot overwrite provenance."""
    if not lines or lines[0].strip() != "---":
        return {}, 0
    end = next((i for i in range(1, len(lines)) if lines[i] in ("---", "...")), None)
    if end is None:
        return {}, 0

    import yaml

    try:
        data = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise ValueError("Invalid Markdown YAML front matter. Check the opening header.") from exc
    if data is None:
        return {}, end + 1
    if not isinstance(data, dict):
        raise ValueError("Markdown front matter must contain named fields.")

    fields = {}
    for name, value in data.items():
        items = value if isinstance(value, list) else [value]
        values = [str(v).strip() for v in items if v is not None and not isinstance(v, (dict, list, set))]
        if any(values):
            fields[f"frontmatter.{name}"] = [v for v in values if v]
    return fields, end + 1


def sections(lines, start):
    """Yield a heading path and line range for each section, ignoring fenced code."""
    headings = {}
    fence = None
    for i in range(start, len(lines)):
        line = lines[i]
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
            continue
        opening = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if opening:
            fence = opening[1]
            continue
        match = re.match(r" {0,3}(#{1,6})\s+(.+)", line)
        if match:
            if i > start:
                yield start, i, list(headings.values())
            level = len(match[1])
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = match[2].strip()
            start = i
    yield start, len(lines), list(headings.values())


def _section_pages(lines: list[str], source_type: str) -> list[dict]:
    fields, start = front_matter(lines)
    pages = []
    for first, end, headings in sections(lines, start):
        text = "\n".join(lines[first:end]).strip()
        if text:
            pages.append({"page": len(pages) + 1, "source_type": source_type,
                          "location": f"line={first + 1}" if headings or end < len(lines) else "document",
                          "text": text, "heading_path": headings,
                          "fields": {**fields, "line_range": f"{first + 1}–{end}"}})
    return pages


def read_markdown(path: Path) -> list[dict]:
    return _section_pages(path.read_text(encoding="utf-8-sig").splitlines(), "markdown")


def read_word(path: Path) -> list[dict]:
    """Paragraphs and tables of a .docx, with its headings kept. The line in a citation counts non-empty paragraphs."""
    from defusedxml.ElementTree import fromstring
    with ZipFile(path) as archive:
        body = fromstring(archive.read("word/document.xml")).find("{*}body")

    def text(node):
        return "".join(t.text or "" for t in node.iter() if t.tag.endswith("}t")).strip()

    lines = []
    for block in body if body is not None else ():
        if block.tag.endswith("}tbl"):
            lines += [" | ".join(text(cell) for cell in row.findall("{*}tc")) for row in block.findall("{*}tr")]
        elif block.tag.endswith("}p") and (words := text(block)):
            style = block.find("{*}pPr/{*}pStyle")
            name = next(iter(style.attrib.values()), "") if style is not None else ""
            level = re.fullmatch(r"(?:Heading([1-6])|Title)", name)
            lines.append(f"{'#' * int(level[1] or 1)} {words}" if level else words)
    return _section_pages(lines, "word")


# ---- PowerPoint: one page per slide ----------------------------------------------------------------------------------


def _slides(path):
    from defusedxml.ElementTree import fromstring
    with ZipFile(path) as archive:
        manifest = fromstring(archive.read("ppt/presentation.xml"))
        rels = fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        targets = {item.get("Id"): item.get("Target") for item in rels if item.get("TargetMode") != "External"}
        for slide in manifest.findall(".//{*}sldIdLst/{*}sldId"):
            rid = next(v for k, v in slide.attrib.items() if k.endswith("}id"))
            target = targets[rid]
            name = target.lstrip("/") if target.startswith("/") else str(PurePosixPath("ppt") / target)
            root = fromstring(archive.read(name))
            yield "\n".join("".join(node.text or "" for node in p.findall(".//{*}t"))
                            for p in root.findall(".//{*}p")).strip()


def read_powerpoint(path: Path) -> list[dict]:
    return [{"page": number, "source_type": "powerpoint", "location": f"slide={number}", "text": text,
             "fields": {"slide": str(number)}, "heading_path": [text.splitlines()[0][:100]]}
            for number, text in enumerate(_slides(path), 1) if text]


# ---- tables as text: whole rows, so open questions can cite them -----------------------------------------------------


def sheet_names(path: Path) -> list[str]:
    """Populated worksheets; [""] for a file without sheets."""
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        return [""]
    import openpyxl
    with closing(openpyxl.load_workbook(path, read_only=True, data_only=True)) as book:
        return [sheet.title for sheet in book.worksheets
                if any(any(v not in (None, "") for v in row) for row in sheet.iter_rows(values_only=True))]


def read_rows(path: Path, sheet: str) -> tuple[list[str], list]:
    """(column names, up to MAX_ROWS rows) of a CSV, TSV or worksheet."""
    def split(rows):
        header = next(rows, None) or ()
        names = [str(h) if h not in (None, "") else f"column_{i + 1}" for i, h in enumerate(header)]
        return names, [row for _, row in zip(range(MAX_ROWS), rows)]
    if sheet:
        import openpyxl
        with closing(openpyxl.load_workbook(path, read_only=True, data_only=True)) as book:
            return split(book[sheet].iter_rows(values_only=True))
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return split(csv.reader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ","))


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


def read_table(path: Path) -> list[dict]:
    pages = []
    for sheet in sheet_names(path):
        names, body = read_rows(path, sheet)
        columns = chosen_columns(path, names, body)
        narrated = [names[i] for i in columns]
        lines = [(n, render_row(narrated, [row[i] if i < len(row) else None for i in columns], n))
                 for n, row in enumerate(body, 2)]
        lines = [(n, text) for n, text in lines if not text.endswith(": ")]
        title = path.name + (f" · sheet {sheet}" if sheet else "")
        for group in group_rows(lines):
            where = f"{group[0][0]}-{group[-1][0]}"
            pages.append({
                "page": len(pages) + 1, "source_type": "table_text",
                "text": f"{title}\ncolumns: {', '.join(narrated)}\n" + "\n".join(text for _, text in group),
                "location": (f"sheet={sheet};" if sheet else "") + f"rows={where}",
                "fields": {"row_range": where, **({"worksheet": sheet} if sheet else {})}})
    return pages


# ---- everything else that is text: notes, code, XML, HTML, logs ------------------------------------------------------


class _Visible(HTMLParser):
    """The text a reader sees: no tags, scripts or styles."""

    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style")

    def handle_endtag(self, tag):
        self.hidden -= tag in ("script", "style") and self.hidden > 0

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def read_text(path: Path) -> list[dict]:
    """Whole lines packed into passages, cited by line range."""
    content = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix.lower() in {".html", ".htm"}:
        page = _Visible()
        page.feed(content)
        content = "".join(page.parts)
    lines = [(n, line) for n, line in enumerate(content.splitlines(), 1) if line.strip()]
    return [{"page": number, "source_type": "text", "text": "\n".join(line for _, line in group),
             "location": f"lines={group[0][0]}-{group[-1][0]}", "fields": {}}
            for number, group in enumerate(group_rows(lines, PAGE_CHARS), 1)]


READERS = {"pdf_text": read_pdf, "markdown": read_markdown, "word": read_word, "powerpoint": read_powerpoint,
           "table_text": read_table, "text": read_text}
SQL = "sql_big"  # not read as text: asked in SQL, see tables.py
FORMATS = {".pdf": ("pdf_text", "PDF"), ".md": ("markdown", "Markdown"), ".markdown": ("markdown", "Markdown"),
           ".docx": ("word", "Word"), ".pptx": ("powerpoint", "PowerPoint"), ".pptm": ("powerpoint", "PowerPoint"),
           ".csv": (SQL, "CSV"), ".tsv": (SQL, "TSV"), ".xlsx": (SQL, "Excel"), ".xlsm": (SQL, "Excel"),
           ".parquet": (SQL, "Parquet"), ".json": (SQL, "JSON"), ".jsonl": (SQL, "JSON"), ".ndjson": (SQL, "JSON")}
ROWS_AS_TEXT = {".csv", ".tsv", ".xlsx", ".xlsm"}  # tables that can also be embedded row by row


def detect(path: Path) -> tuple[str, str] | None:
    """(reader, format name), or None for a binary file nothing here can read."""
    if known := FORMATS.get(path.suffix.lower()):
        return known
    with path.open("rb") as stream:
        head = stream.read(8192)
    if not head or b"\0" in head:
        return None
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start < len(head) - 4:  # a character cut at the end of the sample is fine
            return None
    return "text", path.suffix.lstrip(".").upper() or "Text"


def read_pages(path: Path, reader: str) -> list[dict]:
    try:
        pages = READERS[reader](path)
    except Exception as exc:
        raise ValueError(f"{path.name} could not be read ({type(exc).__name__}: {str(exc)[:120]}).") from exc
    if not any(page["text"].strip() for page in pages):
        raise ValueError(f"{path.name} has no readable text. A scanned PDF needs OCR first.")
    return pages
