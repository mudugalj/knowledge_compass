"""CH2: retrieve small structure-aware children with bounded parent context."""

from __future__ import annotations

from . import structure

PARENT_CONTEXT_CHARS = 3600


def chunk_page(text: str, page_no: int, chunk_chars: int, overlap_chars: int) -> list[dict]:
    records = structure.chunk_page(text, page_no, chunk_chars, overlap_chars)
    parents = structure.section_texts(text)
    for record in records:
        key = record["parent_id"].rsplit("-", 1)[-1]
        parent = parents.get(key, "")
        record["parent_text"] = parent[:PARENT_CONTEXT_CHARS]
    return records
