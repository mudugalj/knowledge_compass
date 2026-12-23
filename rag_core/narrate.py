"""Turn structured rows into short, self-contained sentences that retrieve well.

Thumb rule: data that carries meaning (a schema, a glossary, a policy table) becomes narration and is
chunked like any document. Data you filter or total up goes to SQL instead (see rag_core/routing.py).

Each narrative has two parts:
  text      what a reader sees and what is embedded
  metadata  hidden fields used to filter and rank, never shown in the answer
"""

from pathlib import Path

from defusedxml import ElementTree

from .tables.xml_export import sample_rows, schema_sheets

Narrative = dict  # {"text": str, "metadata": dict}


def readable(name: str) -> str:
    """`Bk_Number_x0020_Repeat` -> `Bk_Number Repeat`: undo XML's escaped spaces."""
    return name.replace("_x0020_", " ")


def readable_path(path: str) -> str:
    """Show a path once per level: `A1/A1/Group/D3` -> `A1 > Group > D3`."""
    parts = [readable(part) for part in path.split("/")]
    return " > ".join(part for i, part in enumerate(parts) if i == 0 or part != parts[i - 1])


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def element_sentence(row: dict, schema: str) -> Narrative:
    where = readable_path(row["xml_path"])
    occurs = {"0": "optional", "": "required"}.get(row["min_occurs"], f"at least {row['min_occurs']}")
    repeat = "can repeat" if row["max_occurs"] in ("unbounded", ) or row["max_occurs"] not in ("", "1") else "appears once"
    kind = f"of type {readable(row['type'])}" if row["type"] else "a group"
    parts = [f"In the XSD schema {schema}, the element {readable(row['element'])} ({where}) is {kind}; it is {occurs} and {repeat}."]
    if row["child_count"]:
        parts.append(f"It contains {_plural(int(row['child_count']), 'child element')}.")
    if row["documentation"]:
        parts.append(row["documentation"])
    return {"text": " ".join(parts), "metadata": {"kind": "element", "element": row["element"], "path": row["xml_path"],
                                                     "type": row["type"], "schema": schema}}


def type_sentence(row: dict, schema: str) -> Narrative:
    facets = [f"{name} {row[name]}" for name in ("pattern", "maxLength", "minLength", "totalDigits", "fractionDigits", "length")
              if row.get(name)]
    base = f"based on {row['base']}" if row["base"] else "a complex type"
    enums = f" It allows {_plural(int(row['enumeration_count']), 'listed value')}." if int(row["enumeration_count"]) else ""
    rules = f" Rules: {', '.join(facets)}." if facets else ""
    return {"text": f"In the XSD schema {schema}, the type {row['type']} is {base}.{rules}{enums}",
            "metadata": {"kind": "type", "type": row["type"], "schema": schema}}


def enumeration_sentence(row: dict, schema: str) -> Narrative:
    label = f" meaning {row['label']}" if row["label"] else ""
    return {"text": f"In the XSD schema {schema}, {row['type']} allows the value {row['value']}{label}.",
            "metadata": {"kind": "enumeration", "type": row["type"], "value": row["value"], "schema": schema}}


def sample_sentence(row: dict, source: str) -> Narrative:
    where = readable_path(row["group_path"])
    return {"text": f"In the XML file {source}, {readable(row['element'])} (under {where}) has the value {row['value'] or 'empty'}.",
            "metadata": {"kind": "value", "element": row["element"], "path": row["xml_path"], "source": source}}


SENTENCES = {"elements": element_sentence, "types": type_sentence, "enumerations": enumeration_sentence}


def schema_narratives(path: Path) -> list[Narrative]:
    """One sentence per element, type and enumeration value of an XSD."""
    schema = path.stem.replace("_XML_Schema", "").replace("_", " ")
    sheets = schema_sheets(path)
    return [SENTENCES[name](row, schema) for name, rows in sheets.items() for row in rows]


def leaf_rows(path: Path) -> list[dict]:
    """Plain XML: every element that holds text, in the same shape as the sample-value rows."""
    rows = []

    def walk(node, parent_path):
        here = f"{parent_path}/{node.tag}" if parent_path else node.tag
        text = (node.text or "").strip()
        if text and len(node) == 0:
            rows.append({"row": len(rows) + 1, "xml_path": here, "element": node.tag, "group_path": parent_path, "value": text})
        for child in node:
            walk(child, here)

    walk(ElementTree.parse(path).getroot(), "")
    return rows


def sample_narratives(path: Path) -> list[Narrative]:
    """One sentence per filled-in value. Uses the MAS610 `<value>` layout, else any element with text."""
    source = path.stem.replace("_", " ")
    return [sample_sentence(row, source) for row in sample_rows(path) or leaf_rows(path)]


def narratives(path: Path) -> list[Narrative]:
    """Narrate an XSD (schema) or an XML (sample values)."""
    return schema_narratives(path) if path.suffix.lower() == ".xsd" else sample_narratives(path)


def as_pages(path: Path) -> list[dict]:
    """Connector pages: one citable sentence each, with the metadata kept in hidden fields."""
    pages = []
    for number, item in enumerate(narratives(path), start=1):
        meta = item["metadata"]
        label = meta.get("path") or f"{meta.get('type', '')}.{meta.get('value', '')}".strip(".")
        pages.append({"page": number, "text": item["text"], "location": f"{meta['kind']}={label}",
                      "source_type": "narrative", "fields": meta})
    return pages
