"""Helpers shared by PDF strategies."""

from __future__ import annotations

import re


def fixed_windows(text: str, chunk_chars: int, overlap_chars: int) -> list[str]:
    """Create bounded character windows, preferring a nearby word boundary."""
    text = " ".join(text.split())
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + chunk_chars, len(text))
        if end < len(text):
            boundary = text.rfind(" ", start + chunk_chars * 3 // 4, end)
            if boundary > start:
                end = boundary
        part = text[start:end].strip()
        if part:
            chunks.append(part)
        if end >= len(text):
            break
        start = max(start + 1, end - overlap_chars)
    return chunks


def chunk_record(page_no: int, part_no: int, text: str, **extra) -> dict:
    """Build the shared record consumed by both RAG frontends."""
    return {
        "page": page_no,
        "part": part_no,
        "chunk": part_no,
        "chunk_id": f"p{page_no}-c{part_no}",
        "text": text,
        "heading_path": [],
        "parent_id": None,
        "parent_text": None,
        "metadata": {},
        **extra,
    }


def is_heading(line: str, first_line: bool = False) -> bool:
    """Conservative heading heuristic for extracted PDF text without layout data."""
    line = line.strip()
    if not line or len(line) > 105 or len(line.split()) > 14:
        return False
    # Bibliographic lines, author credit and page artifacts are common in PDFs
    # and often look like title case when layout/font signals are unavailable.
    if re.search(r"[&©]", line) or re.search(r"\b(edition|prof\.?|dr\.?|university|copyright)\b", line, re.I):
        return False
    if re.match(r"^(chapter|section|figure|table)\b", line, re.I):
        return True
    if re.match(r"^\d{1,2}(?:\.\d+)*\s+[A-Za-z]{3,}", line):
        return True
    letters = [c for c in line if c.isalpha()]
    if letters and len(letters) >= 5 and all(c.isupper() for c in letters):
        return True
    # Title-like short standalone lines, while excluding sentence-like prose.
    words = line.split()
    title_case = sum(word[:1].isupper() for word in words if word[:1].isalpha())
    title_connector = re.search(r"\b(of|and|for|in|to|with|from|on|by)\b", line, re.I)
    if (len(words) >= 3 and title_connector and
            title_case / max(len(words), 1) >= 0.72 and not re.search(r"[.!?;]$", line)):
        return True
    # Extracted PDFs often put the section title first on a page without a
    # blank line or font metadata. Treat only a concise, complete first line as
    # a likely title; reject sentence fragments such as the PKU sentence ending
    # in "can" on page 237.
    continuation_words = {
        "a", "an", "and", "because", "can", "for", "from", "in", "into",
        "is", "of", "on", "or", "the", "to", "with", "while", "which",
    }
    if first_line and 3 <= len(words) <= 14 and not re.search(r"[.!?;:]$", line):
        return words[-1].lower().strip(",") not in continuation_words
    return False
