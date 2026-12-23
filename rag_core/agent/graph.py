"""How the assets of a workspace connect, derived from metadata already on disk. No model is involved.

Nodes: workspace, datasets, documents, tables, tags, agent and tools. Links come from membership, shared table
columns, document type, and the appendix numbers that documents and tables both mention.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

from ..bigdata.store import connect
from ..metadata import doc_type
from .harness import TOOLS

APPENDIX = re.compile(r"\bAppendi(?:x|ces)\s+([A-M][0-9]?)\b")
GENERIC = {"label", "value", "documentation", "note", "name", "group", "section"}  # too vague to mean a relation
MAX_TAGS = 5


def build(title: str, collection, agent=None, assistants=()) -> dict:
    nodes, links, tags = {}, [], {}

    def node(key, label, kind, **details):
        nodes.setdefault(key, {"id": key, "label": label, "kind": kind, "details": details})
        return key

    def link(a, b, label=""):
        links.append({"source": a, "target": b, "label": label})

    root = node("workspace", title, "workspace")

    def home(source):
        name = source.get("dataset") or title
        if name == title:
            return root
        key = node("dataset:" + name, name, "dataset")
        if not any(x["target"] == key for x in links):
            link(root, key, "contains")
        return key

    for source, pipeline in collection.pipelines + collection.native:
        records = pipeline.records
        label = source["label"].split("/")[-1]
        kind = doc_type(label)
        mentioned = sorted({m for r in records for m in APPENDIX.findall(r.get("text", ""))})
        key = node("doc:" + source["label"], label, "document", type=kind, passages=len(records),
                   appendices=", ".join(mentioned))
        link(home(source), key, "holds")
        link(key, node("type:" + kind, kind, "tag"), "type")
        for item in mentioned:
            tags.setdefault(item, set()).add(key)

    tables = []
    for big in collection.big:
        db = connect(big.tables)
        for table in big.tables:
            columns = [c[0] for c in db.execute(f'DESCRIBE "{table.name}"').fetchall()]
            rows = db.execute(f'SELECT count(*) FROM "{table.name}"').fetchone()[0]
            key = node(f"table:{big.dataset}/{table.name}", table.name, "table", rows=rows, columns=", ".join(columns))
            link(home({"dataset": big.dataset}), key, "holds")
            tables.append((key, db, table.name, columns))
            if "appendix" in columns:
                for (value,) in db.execute(f'SELECT DISTINCT appendix FROM "{table.name}"').fetchall():
                    for item in re.findall(r"[A-M][0-9]?", str(value or "")):
                        tags.setdefault(item, set()).add(key)

    for i, (a, db_a, name_a, cols_a) in enumerate(tables):
        for b, db_b, name_b, cols_b in tables[i + 1:]:
            if shared := sorted((set(cols_a) & set(cols_b)) - GENERIC):
                link(a, b, "joins on " + ", ".join(shared[:3]))
    for a, db, name, cols in tables:  # a `data_type` column points at the table that lists each type's values
        for b, other_db, other, other_cols in tables:
            if "data_type" in cols and "type" in other_cols and a != b:
                wanted = {r[0] for r in db.execute(f'SELECT DISTINCT data_type FROM "{name}"').fetchall()}
                if wanted & {r[0] for r in other_db.execute(f'SELECT DISTINCT "type" FROM "{other}"').fetchall()}:
                    link(a, b, "data_type → type")

    shared_tags = Counter({t: len(members) for t, members in tags.items() if len(members) > 1})
    for item, _ in shared_tags.most_common(MAX_TAGS):
        key = node("appendix:" + item, "Appendix " + item, "tag")
        for member in sorted(tags[item]):
            link(member, key, "mentions")

    lead = None
    for member in ([agent] if agent else []) + list(assistants):
        key = node("agent:" + member.name, member.name, "agent", about=member.description,
                   keywords=", ".join(member.keywords))
        if member is agent:
            lead = key
            link(key, root, "works on")
        else:
            link(lead or root, key, "invokes")
        for tool in member.tools:
            link(key, node("tool:" + tool, tool, "tool", does=TOOLS[tool]), "uses")
    return {"nodes": list(nodes.values()), "links": links}
