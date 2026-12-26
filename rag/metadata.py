"""Derive quality metadata for every file, by rules you can read. No model is involved.

Two levels, kept out of the answer text but used for retrieval and citations:

  document   title, doc_type, period       from front matter, PDF properties, filename and first page
  section    heading                       from the first short line of a page, slide or Markdown section

How it is used:
  1. a short hidden prefix is added to the text that is embedded and word-matched
  2. a question that names a period (2024Q3, 2025) or a kind of document (policy, report) gets a small score
     bonus for chunks whose metadata agrees (see metadata_bonus)
"""

import re
from pathlib import Path

QUARTER = re.compile(r"\b(20\d\d)\s*[-_ ]?Q([1-4])\b|\bQ([1-4])\s*[-_ ]?(20\d\d)\b", re.I)
YEAR = re.compile(r"\b(20\d\d)\b")
DOC_TYPES = {  # first match wins; words are looked for in the file name and the title
    "policy": ("policy", "procedure", "standard"),
    "notice": ("notice", "directive", "circular"),
    "guideline": ("guideline", "guidance", "guide"),
    "faq": ("faq", "questions"),
    "report": ("report", "results", "summary", "commentary", "review"),
    "schema": ("schema", "xsd"),
    "lecture": ("lecture", "slides", "course"),
    "legislation": ("act", "regulation", "law"),
    "data": ("data", "transactions", "orders", "revenue", "targets", "glossary", "taxonomy"),
}
HEADING_MAX = 90  # characters; longer first lines are sentences, not headings


def periods(text: str) -> list[str]:
    """`2024Q3` and `Q3 2024` both give `2024Q3`; every year seen also gives `2024`."""
    found = []
    for match in QUARTER.finditer(text):
        year, quarter = (match[1], match[2]) if match[1] else (match[4], match[3])
        found += [f"{year}Q{quarter}", year]
    found += YEAR.findall(text)
    return list(dict.fromkeys(found))


def doc_type(*texts: str) -> str:
    haystack = " ".join(texts).casefold()
    words = set(re.findall(r"[a-z]+", haystack))
    for kind, keys in DOC_TYPES.items():
        if words & set(keys):
            return kind
    return "document"


def humanize(stem: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_\-]+", " ", stem)).strip()


def page_heading(text: str) -> str:
    """The first short line without a final full stop: a slide title, a numbered heading, a Markdown heading."""
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if not line:
            continue
        if len(line) <= HEADING_MAX and not line.endswith((".", ",", ";", ":")) and len(line.split()) >= 1:
            return re.sub(r"^\d+(\.\d+)*[.)]?\s+", "", line)
        return ""
    return ""


def document_title(path: Path, pages: list[dict]) -> str:
    """Front matter title, else the first heading of the first page, else the file name."""
    first = pages[0] if pages else {}
    front = first.get("fields", {}).get("frontmatter.title")
    if front:
        return str(front[0] if isinstance(front, list) else front)
    heading = page_heading(first.get("text", ""))
    return heading if heading and len(heading.split()) >= 2 else humanize(path.stem)


def document_metadata(path: Path, pages: list[dict]) -> dict:
    title = document_title(path, pages)
    sample = " ".join(p.get("text", "")[:600] for p in pages[:2])
    return {"title": title, "doc_type": doc_type(path.stem, title),
            "period": periods(f"{path.stem} {title}") or periods(sample)[:4]}


def enrich_pages(path: Path, pages: list[dict], reader: str = "") -> dict:
    """Add the document's title, type and period, and a heading, to every page. What the reader found is kept."""
    meta = document_metadata(path, pages)
    for page in pages:
        fields = page.setdefault("fields", {})
        for key, value in meta.items():
            fields.setdefault(key, value)
        if not page.get("heading_path") and (page.get("source_type") or reader) in {"pdf_text", "powerpoint"}:
            if heading := page_heading(page.get("text", "")):
                page["heading_path"] = [heading]
    return meta


def prefix(metadata: dict) -> str:
    """The hidden context line placed before a chunk's text when it is embedded."""
    parts = [metadata.get("title", ""), metadata.get("doc_type", ""), " ".join(metadata.get("period") or [])]
    line = " · ".join(p for p in parts if p)
    return f"Document: {line}" if line else ""


def question_hints(question: str) -> dict:
    words = set(re.findall(r"[a-z]+", question.casefold()))
    kinds = {kind for kind, keys in DOC_TYPES.items() if words & set(keys) and kind != "data"}
    return {"periods": set(periods(question)), "doc_types": kinds}


def metadata_bonus(hints: dict, metadata: dict | None) -> tuple[float, list[str]]:
    """0 to 1 plus the reasons. A period match is worth more than a document-type match."""
    if not metadata or not (hints["periods"] or hints["doc_types"]):
        return 0.0, []
    score, why = 0.0, []
    mine = set(metadata.get("period") or [])
    if hints["periods"] & mine:
        score += 0.7
        why.append("period " + ", ".join(sorted(hints["periods"] & mine)))
    elif hints["periods"] and mine and not (hints["periods"] & mine):
        score -= 0.3  # the question names a period and this document is about a different one
    if metadata.get("doc_type") in hints["doc_types"]:
        score += 0.3
        why.append(f"type {metadata['doc_type']}")
    return max(-0.3, min(score, 1.0)), why
