"""Pre-filter the candidate set before hybrid ranking, in both frontends."""

from dataclasses import dataclass, field
from pathlib import Path

from . import cosine


@dataclass(frozen=True)
class Filters:
    """OR within a field, AND across fields. An optional topic uses vector similarity."""
    fields: dict[str, list[str]] = field(default_factory=dict)
    topic: str = ""
    min_similarity: float = 0.5

    @property
    def active(self):
        return bool(self.fields or self.topic.strip())

    def __post_init__(self):
        if not -1 <= self.min_similarity <= 1:
            raise ValueError("Topic similarity must be between -1 and 1.")
        if not isinstance(self.fields, dict):
            raise ValueError("Filters must be a JSON object mapping fields to lists of strings.")
        for name, choices in self.fields.items():
            if not isinstance(choices, list) or not choices or not all(isinstance(v, str) for v in choices):
                raise ValueError(f"Use a non-empty list of strings for {name}.")


def attributes(row: dict, source: str) -> dict[str, list[str]]:
    """Expose comparable string values, including metadata from older PDF indexes."""
    meta = row["metadata"]
    values = {"source": [source or Path(row["source"]).name]}
    for key in ("source_type", "native_locator", "revision"):
        if row.get(key):
            values[key] = [str(row[key])]
    if row.get("source_type", "").startswith("pdf"):
        values["page"] = [str(row["page"])]
    for name, value in meta.items():
        if name == "location":
            if str(value).startswith(("page=", "line=", "row=")) or value == "document":
                continue
        if name == "page" and not row["source_type"].startswith("pdf"):
            continue
        if value:
            items = value if isinstance(value, list) else [value]
            values[name] = [str(v) for v in items]
    return values


def choices(groups) -> dict[str, list[str]]:
    """Only offer filters actually present in the selected sources."""
    options = {}
    for source, rows in groups:
        for row in rows:
            for key, items in attributes(row, source).items():
                options.setdefault(key, set()).update(items)
    return {key: sorted(values, key=int if key == "page" else str.casefold)
            for key, values in options.items()}


def select(rows: list[dict], source: str, filters: Filters, topic_vector=None) -> list[dict]:
    """Return only eligible rows. Never fall back to the full index on zero matches."""
    if not filters.active:
        return rows
    if not rows:
        return []
    if filters.topic.strip() and topic_vector is None:
        raise ValueError("Provide an embedding for the topic filter.")

    selected = []
    for row in rows:
        values = attributes(row, source)
        if any(set(wanted).isdisjoint(values.get(key, ())) for key, wanted in filters.fields.items()):
            continue
        if topic_vector is not None:
            similarity = cosine(row["vector"], topic_vector)
            if similarity < filters.min_similarity:
                continue
            row = dict(row, topic_similarity=similarity)
        selected.append(row)

    # A full image or parent section could put filtered-out siblings back in the prompt.
    if len(selected) != len(rows):
        allowed = {row["chunk_id"] for row in selected}
        partial = {r["page"] for r in rows if r["chunk_id"] not in allowed}
        selected = [dict(r, parent_text=None, partial_page=True) if r["page"] in partial else r
                    for r in selected]
    return selected
