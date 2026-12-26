"""Split a page into passages. Four strategies, each optionally with "+metadata" (a hidden title, type and period line).

    fixed          1,400-character pieces that overlap by 250; simple, predictable, the default
    structure      split at headings and paragraphs
    hierarchical   small structured pieces for search, their whole section as context
    semantic       split where neighbouring sentences stop being similar (slowest)
"""

import math
import re

from .metadata import prefix

VERSIONS = {"fixed": "CH0-fixed-v1", "structure": "CH1-structure-v1", "hierarchical": "CH2-hierarchical-v1",
            "metadata": "CH3-metadata-v2", "semantic": "CH4-semantic-v1"}  # part of each index name
STRATEGIES = ("fixed", "structure", "hierarchical", "semantic")
DEFAULT_STRATEGY = "fixed+metadata"
PARENT_CONTEXT_CHARS = 3600
SIMILARITY_BOUNDARY = 0.58


def version_for(name: str) -> str:
    core, *extra = name.split("+")
    if core not in STRATEGIES or extra not in ([], ["metadata"]):
        raise ValueError(f"Choose one strategy ({', '.join(STRATEGIES)}) and optional +metadata.")
    return "+".join(VERSIONS[part] for part in (core, *extra))


def chunk_page(text: str, page_no: int, name: str, chunk_chars: int = 1400, overlap_chars: int = 250,
               embed=None, page: dict | None = None) -> list[dict]:
    """Run one strategy, then add the metadata of the page it came from."""
    version = version_for(name)
    core, _, extra = name.partition("+")
    if core == "semantic":
        if embed is None:
            raise ValueError("Semantic chunking requires the embedding model.")
        records = _semantic(text, page_no, chunk_chars, overlap_chars, embed)
    else:
        records = {"fixed": _fixed, "structure": _structure, "hierarchical": _hierarchical}[core](
            text, page_no, chunk_chars, overlap_chars)
    for record in records:
        if extra:
            enrich(record, page or {})
        record["chunking_strategy"], record["chunking_version"] = name, version
    return records


def enrich(record: dict, page: dict) -> None:
    """Attach the page's fields to a passage. Title, type, period and heading are embedded with it, never shown."""
    headings = page.get("heading_path") or record["heading_path"]
    record["heading_path"] = headings
    heading = " > ".join(headings)
    fields = {**page.get("fields", {}), "source_type": page.get("source_type", "document"),
              "location": page.get("location", f"page={record['page']}"), "heading_path": headings}
    record["metadata"] = fields
    context = "\n".join(line for line in (prefix(fields), f"Section: {heading}" if heading else "") if line)
    if context:
        record["embedding_text"] = f"{context}\n{record['text']}"


def embedding_text(record: dict) -> str:
    """Text sent to the embedding model; metadata strategies may enrich it."""
    return record.get("embedding_text") or record["text"]


def context_text(record: dict) -> str:
    """Text passed to generation with the connector's source location."""
    location = record.get("location", f"page={record['page']}")
    child = f"[{location}] (passage {record.get('part', record.get('chunk', 1))})\n{record['text']}"
    parent = record.get("parent_text")
    if parent and parent.strip() and parent.strip() != record["text"].strip():
        return (f"[{location}] section context\n{parent}\n\n"+
                f"[Retrieved child passage]\n{child}")
    return child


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


def _fixed(text: str, page_no: int, chunk_chars: int, overlap_chars: int) -> list[dict]:
    return [chunk_record(page_no, i, part) for i, part in enumerate(
        fixed_windows(text, chunk_chars, overlap_chars), start=1
    )]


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


def _structure(text: str, page_no: int, chunk_chars: int, overlap_chars: int) -> list[dict]:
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


def _hierarchical(text: str, page_no: int, chunk_chars: int, overlap_chars: int) -> list[dict]:
    records = _structure(text, page_no, chunk_chars, overlap_chars)
    parents = section_texts(text)
    for record in records:
        record["parent_text"] = parents.get(record["parent_id"].rsplit("-", 1)[-1], "")[:PARENT_CONTEXT_CHARS]
    return records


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


def _semantic(text: str, page_no: int, chunk_chars: int, overlap_chars: int,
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
