"""Match explicit question constraints and apply human evidence choices."""

from collections import Counter
from pathlib import Path
import re

from .filters import Filters


def question_filters(question, options):
    """Use only exact, unambiguous source names and explicit page or tag references."""
    fields = {}
    text = question.casefold()
    files = options.get("source", [])
    counts = Counter(Path(entry).name.casefold() for entry in files)
    matches = []
    for name in files:
        short = Path(name).name
        target = short if counts[short.casefold()] == 1 else name
        if re.search(r"(?<![\w/.-])" + re.escape(target.casefold()) + r"(?![\w/])", text):
            matches.append(name)
    if matches:
        fields["source"] = matches
    pages = re.findall(r"\bpage\s*(?:[=:]\s*)?(\d+)\b", text)
    if "page" in options and pages and not re.search(r"\bpage\s*\d+\s*(?:[-–]|to\b)", text):
        fields["page"] = list(dict.fromkeys(pages))
    for field, values in options.items():
        if not field.startswith("frontmatter."):
            continue
        key = re.escape(field.removeprefix("frontmatter.").casefold())
        pattern = rf'(?<!\w){key}\s*[=:]\s*(?:"([^"]+)"|([^\s,;?]+))'
        requested = {quoted or word.rstrip(".") for quoted, word in re.findall(pattern, text)}
        hits = [v for v in values if v.casefold() in requested]
        if requested:
            # An unknown exact value must return no hits, not broaden the search.
            fields[field] = hits or sorted(requested)
    return Filters(fields)


def approved_evidence(rows, choices):
    """Don't put excluded siblings back into the prompt through a parent or full page."""
    removed = {(r["source_file"], r.get("page")) for r, use in zip(rows, choices) if not use}
    return [dict(row, parent_text=None, partial_page=True)
            if (row["source_file"], row.get("page")) in removed else row
            for row, use in zip(rows, choices) if use]
