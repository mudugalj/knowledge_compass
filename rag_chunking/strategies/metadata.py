"""CH3 enriches existing chunks without changing their boundaries."""

import re


def section_type(text: str) -> str:
    """A transparent rule-based hint. It is not a model prediction."""
    for pattern, label in [
        (r"definition|defined as|refers to|is called", "definition"),
        (r"mechanism|pathway|synthesis|metabolism|cycle|reaction", "process or mechanism"),
        (r"disorder|disease|clinical|patient|symptom", "clinical topic"),
        (r"table|figure|diagram", "table or figure"),
    ]:
        if re.search(rf"\b({pattern})\b", text, re.I):
            return label
    return "general explanation"


def enrich(record: dict, page: dict) -> None:
    """Combine connector fields with attributes of the individual passage."""
    headings = page.get("heading_path") or record["heading_path"]
    record["heading_path"] = headings
    heading = " > ".join(headings)
    source_type = page.get("source_type", "document")
    fields = {
        **page.get("fields", {}),
        "source_type": source_type,
        "location": page.get("location", f"page={record['page']}"),
        "heading_path": headings,
        "section_type": section_type(f"{heading} {record['text']}"),
    }
    if source_type.startswith("pdf") or source_type == "document":
        fields["page"] = record["page"]
    record["metadata"] = fields
    from rag_core.metadata import prefix  # the hidden document line: title, type, period
    context = "\n".join(line for line in (prefix(fields), f"Section: {heading}" if heading else "") if line)
    if context:
        record["embedding_text"] = f"{context}\n{record['text']}"
