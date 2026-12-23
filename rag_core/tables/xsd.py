"""Look up XSD member labels and trace their uses in the existing schema inventory.

The import writes children before parents. Use xml_path to recover each enclosing
type, then follow local type references. A sibling field is evidence of a shared
group, never proof that a reporting rule requires a particular combination.
"""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class SchemaSearch:
    terms: tuple[str, ...]
    count_dimensions: bool = False


def is_schema(source):
    return bool(source.get("binding")) and Path(source["path"]).suffix.lower() == ".xsd"


def _tokens(text):
    """Compare display labels and CamelCase keys while retaining words like Total."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return tuple(t for t in re.findall(r"[^\W_]+", text.casefold()) if t not in {"and", "of", "the", "which"})


def schema_search(question):
    """Recognize a label request without consuming a filter or an aggregate."""
    count = bool(re.search(r"\b(?:how many|count|number of)\b", question, re.I))
    if count and not re.search(r"\bdimensions?\b", question, re.I):
        return None
    if re.search(r'[=<>]|\b(?:sum|average|minimum|maximum|rows?|records?)\b|'
                 r'\b(?:element|name|base|type|value|parent_name|text_value|xml_path)\s*(?::|\b(?:is|equals)\b)',
                 question, re.I):
        return None
    if not re.search(r"\b(search|find|look up|dimensions?|labels?|enumerations?|reporting|fields?|members?)\b",
                     question, re.I):
        return None
    boilerplate = {"search", "find", "look", "up", "provide", "tell", "where", "can", "you",
                   "me", "what", "how", "for", "by", "is", "are", "as", "to", "on", "this", "in", "from",
                   "with", "please", "show", "list", "give", "all", "do", "that", "apply", "include", "my",
                   "used", "use", "uses", "does", "report", "reports", "reporting", "reported", "under",
                   "dimension", "dimensions", "label", "labels", "member", "members", "field", "fields",
                   "schema", "xml", "xsd", "enumeration", "enumerations", "related", "associated", "about"}
    if count:
        boilerplate.update({"count", "number", "many", "there", "distinct", "unique", "different"})
    quoted = re.search(r'["“]([^"”]+)["”]', question)
    terms = _tokens(quoted[1]) if quoted else tuple(w for w in _tokens(question) if w not in boilerplate)
    return SchemaSearch(terms, count) if terms else None


@dataclass(frozen=True)
class Node:
    record: int
    path: str
    kind: str
    name: str
    base: str
    type: str
    value: str
    text: str

    @property
    def parent(self):
        return self.path.rpartition("/")[0]


def _ancestors(node, nodes):
    path = node.parent
    while path:
        if path in nodes:
            yield nodes[path]
        path = path.rpartition("/")[0]


def _owner(node, nodes):
    """An anonymous value element inside a named type belongs to that type."""
    parents = list(_ancestors(node, nodes))
    for parent in parents:
        if parent.kind in {"complexType", "simpleType"} and parent.name:
            return parent
    return next((p for p in parents if p.kind == "element" and p.name), None)


def _label(value, documentation):
    # Some exports put the business label after a machine-readable key.
    match = re.search(r"\bLabel\s+['\"](.+)['\"]\s*$", documentation, re.I)
    return match[1] if match else documentation or value


def _match(terms, label, value):
    """Prefer whole labels. Keep more specific members out of an exact match."""
    rank = 0
    for candidate in (label, value):
        tokens = _tokens(candidate)
        if tokens == terms:
            return 2
        if any(tokens[i:i + len(terms)] == terms for i in range(len(tokens))):
            rank = 1
    return rank


def _references(nodes, types):
    """Resolve direct element types and inline extensions in this XSD only."""
    groups = defaultdict(dict)
    for node in nodes.values():
        if node.kind == "element":
            field, target = node, node.type
        elif node.kind in {"extension", "restriction"}:
            field = next((n for n in _ancestors(node, nodes)
                          if n.kind == "element" or n.name and n.kind in {"simpleType", "complexType"}), None)
            target = node.base
        else:
            continue
        if not field or field.kind != "element" or target not in types:
            continue
        groups[field.parent][field.path] = (field, target, node.record)
    uses = defaultdict(list)
    for group in groups.values():
        for field, target, record in group.values():
            parents = [p.name for p in _ancestors(field, nodes) if p.kind == "element" and p.name]
            # Report exports often wrap a table in a named repeating group.
            scope = parents[0] if parents else "Root"
            if len(parents) >= 3 and scope.replace("_x0020_", " ").lower().endswith(" repeat group"):
                scope = parents[2]
            peers = sorted({t for other, t, _ in group.values() if other != field})
            uses[target].append({"scope": scope, "field": field.name, "record": record,
                                 "path": field.path, "peers": peers})
    return uses


def find_members(cursor, binding, plan, limit, table, marker, field):
    """Search a bounded projection of the selected import. No model or generated SQL."""
    if Path(binding["path"]).suffix.lower() != ".xsd" or not plan.terms or not 1 <= limit <= 20:
        raise ValueError("Choose an imported XSD and a specific label.")
    if binding["rows"] > 250_000:
        raise ValueError("This schema is too large for label search. Use exact column filters instead.")
    columns = ("xml_path", "element", "name", "base", "type", "value", "text_value")
    projection = ", ".join(field(k) if k in binding["headers"] else "NULL" for k in columns)
    cursor.execute(f"SELECT _rag_row, {projection} FROM {table} WHERE _rag_import={marker} "
                   f"AND {field('element')} IN ('element','complexType','simpleType','extension','restriction',"
                   "'enumeration','documentation') ORDER BY _rag_row", (binding["import_id"],))
    nodes = {}
    while batch := cursor.fetchmany(1024):
        for number, *values in batch:
            node = Node(number - 1, *(v or "" for v in values))
            nodes[node.path] = node

    docs = {}
    for node in nodes.values():
        if node.kind == "documentation":
            parent = next((p for p in _ancestors(node, nodes) if p.kind == "enumeration"), None)
            if parent:
                docs[parent.path] = node.text
    types, hits = set(), []
    for node in nodes.values():
        if node.kind != "enumeration":
            continue
        owner = _owner(node, nodes)
        if not owner:
            continue
        if owner.kind != "element":
            types.add(owner.name)
        label = _label(node.value, docs.get(node.path, ""))
        rank = _match(plan.terms, label, node.value)
        if rank:
            hits.append((rank, node, label, owner))
    if not hits:
        return []
    best = max(h[0] for h in hits)
    matches = [h for h in hits if h[0] == best]
    uses = _references(nodes, types)
    if plan.count_dimensions:
        # Aggregate over the complete inventory, before the preview limit. Several
        # member keys may describe the same dimension, and many fields may use it.
        dimensions = {}
        for rank, node, label, owner in matches:
            if rank != 2 or owner.kind == "element" or not uses.get(owner.name):
                continue
            dimensions.setdefault(owner.name, {
                "type": owner.name, "label": label, "member_record": node.record,
                "path": node.path, "references": uses[owner.name]})
        if not dimensions:
            return []
        refs = [r for d in dimensions.values() for r in d["references"]]
        return [{"dimensions": list(dimensions.values()), "count": len(dimensions),
                 "references": len({r["path"] for r in refs}),
                 "sections": sorted({r["scope"] for r in refs}),
                 "peers": sorted({name for ref in refs for name in ref["peers"]}),
                 "terms": list(plan.terms)}]
    results = []
    for rank, node, label, owner in matches[:limit]:
        refs = uses[owner.name] if owner.kind != "element" else []
        if len(refs) > 200:
            raise ValueError("Too many field references. Use a more specific schema or exact filters.")
        results.append({"label": label, "value": node.value, "record": node.record, "path": node.path,
                        "owner": owner.name, "kind": owner.kind, "owner_record": owner.record,
                        "match": "exact" if rank == 2 else "phrase", "total": len(matches),
                        "references": refs, "terms": list(plan.terms)})
    return results


def describe_count(summary):
    """Keep the unit of the count explicit for the CLI and the review screen."""
    label = summary["dimensions"][0]["label"]
    names = ", ".join(d["type"] for d in summary["dimensions"])
    return (f'{summary["count"]} distinct referenced XSD types for “{label}”. '
            f'Counted each named XSD type with an exact member match and a local field reference once. '
            f'{summary["references"]} field references across {len(summary["sections"])} sections. '
            f'Types include {names}.')


def describe(hit):
    """Use only matched values and explicit references in the answer and CLI."""
    scopes = list(dict.fromkeys(ref["scope"] for ref in hit["references"]))
    peers = sorted({name for ref in hit["references"] for name in ref["peers"]})
    text = f'{hit["owner"]} · {hit["label"]} (value {hit["value"]}).'
    if scopes:
        text += " Referenced in " + ", ".join(scopes) + "."
    elif hit["kind"] != "element":
        text += " No direct local field reference found."
    if peers:
        text += " Other enumerated types in the same groups include " + ", ".join(peers) + "."
    return text
