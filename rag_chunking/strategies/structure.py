"""CH1: prefer PDF headings and paragraph boundaries over arbitrary windows.

Text extraction does not expose a reliable document tree for every PDF, so this
strategy uses conservative heading heuristics and falls back to fixed windows
when it cannot find useful structure. Page number remains the citation anchor.
"""

from __future__ import annotations

from .common import chunk_record, fixed_windows, is_heading


def _blocks(text: str) -> list[tuple[str, bool]]:
    blocks: list[tuple[str, bool]] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            value = " ".join(" ".join(paragraph).split())
            if value:
                blocks.append((value, False))
            paragraph.clear()

    first_nonempty = True
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            flush()
        elif is_heading(line, first_line=first_nonempty):
            flush()
            blocks.append((line, True))
            first_nonempty = False
        else:
            paragraph.append(line)
            first_nonempty = False
    flush()
    return blocks


def _sections(text: str) -> list[tuple[str, str]]:
    """Return (heading, section text) pairs, preserving heading breadcrumbs."""
    sections: list[tuple[str, str]] = []
    heading = ""
    body: list[str] = []

    def flush() -> None:
        value = "\n\n".join(body).strip()
        if value:
            sections.append((heading, value))
        body.clear()

    for value, heading_block in _blocks(text):
        if heading_block:
            flush()
            heading = value
            # Keep the heading in the evidence text so small sections remain searchable.
            body.append(value)
        else:
            body.append(value)
    flush()
    if not sections and text.strip():
        sections.append(("", " ".join(text.split())))
    return sections


def chunk_page(text: str, page_no: int, chunk_chars: int, overlap_chars: int) -> list[dict]:
    """Chunk by paragraph/heading blocks, splitting only oversized blocks."""
    sections = _sections(text)
    if not sections:
        return []

    records: list[dict] = []
    part_no = 0
    for section_no, (heading, section_text) in enumerate(sections, start=1):
        parent_id = f"p{page_no}-s{section_no}"
        pieces = fixed_windows(section_text, chunk_chars, overlap_chars) if len(section_text) > chunk_chars else [section_text]
        for piece in pieces:
            part_no += 1
            records.append(chunk_record(
                page_no, part_no, piece,
                heading_path=[heading] if heading else [],
                parent_id=parent_id,
            ))
    return records


def section_texts(text: str) -> dict[str, str]:
    """Expose parent section text to the hierarchical strategy."""
    return {f"s{idx}": section for idx, (_, section) in enumerate(_sections(text), start=1)}
