"""CH4: split text at low-similarity sentence boundaries using embeddings."""

from __future__ import annotations

import math
import re

from .common import chunk_record, fixed_windows

SIMILARITY_BOUNDARY = 0.58


def _sentences(text: str) -> list[str]:
    """Split prose into sentence-like units, keeping paragraph boundaries."""
    sentences = []
    for paragraph in re.split(r"\n\s*\n+", text.strip()):
        paragraph = " ".join(paragraph.split())
        if not paragraph:
            continue
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(])", paragraph)
        sentences.extend(part.strip() for part in parts if part.strip())
    return sentences


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


def chunk_page(text: str, page_no: int, chunk_chars: int, overlap_chars: int,
               embed_text) -> list[dict]:
    """Group adjacent sentences while their embedding similarity stays high.

    A maximum character budget still applies. One sentence of overlap can be
    retained at semantic boundaries when overlap is enabled.
    """
    sentences = _sentences(text)
    if not sentences:
        return []
    vectors = [embed_text(sentence) for sentence in sentences]
    groups: list[str] = []
    current: list[str] = [sentences[0]]
    current_length = len(sentences[0])

    for index in range(1, len(sentences)):
        sentence = sentences[index]
        similarity = _cosine(vectors[index - 1], vectors[index])
        too_large = current_length + len(sentence) + 1 > chunk_chars
        semantic_boundary = similarity < SIMILARITY_BOUNDARY
        if too_large or semantic_boundary:
            groups.append(" ".join(current))
            previous = current[-1] if overlap_chars > 0 and len(current[-1]) <= overlap_chars else ""
            current = [previous, sentence] if previous else [sentence]
            current_length = sum(len(part) for part in current) + max(0, len(current) - 1)
        else:
            current.append(sentence)
            current_length += len(sentence) + 1
    if current:
        groups.append(" ".join(current))

    records: list[dict] = []
    part_no = 0
    for group in groups:
        pieces = fixed_windows(group, chunk_chars, overlap_chars) if len(group) > chunk_chars else [group]
        for piece in pieces:
            part_no += 1
            records.append(chunk_record(page_no, part_no, piece))
    return records
