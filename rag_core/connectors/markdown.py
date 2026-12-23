"""Read Markdown sections and optional YAML front matter without mixing the two."""

from pathlib import Path
import re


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


class MarkdownConnector:
    name = "markdown"

    def read_pages(self, path: Path) -> list[dict]:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        fields, start = front_matter(lines)
        records = []
        for first, end, headings in sections(lines, start):
            text = "\n".join(lines[first:end]).strip()
            if text:
                records.append({
                    "page": len(records) + 1, "source_type": self.name,
                    "location": f"line={first + 1}" if headings or end < len(lines) else "document",
                    "text": text, "heading_path": headings, "fields": {**fields, "line_range": f"{first + 1}–{end}"},
                })
        return records

    def render_pages(self, path: Path, page_numbers: list[int]) -> list:
        return []
