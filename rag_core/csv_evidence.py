"""Resolve references against the selected source list, never arbitrary filesystem paths."""

import os
from pathlib import Path
import re
from urllib.parse import unquote

from .connectors.csv_large import CSVQuery, infer_lookup, query_csv
from .tables.query import query_table
from .tables.routing import description_for, names_for, rank_tables, source_terms
from .tables.xsd import SchemaSearch, is_schema, schema_search
from .tables.families import family_query, grouped_question
from .evidence import pin
from .tables.storage import checksum

MAX_AUTO_TABLES = 3  # tables queried at once when no file is named


def references(text, tables, referring_file=None):
    """Resolve relative links first. A bare name must be unambiguous."""
    text = unquote(text).replace("\\", "/")
    matched = set()
    text = text.casefold()
    for source in tables:
        label = source["label"]
        file = source.get("workbook", label)
        name = Path(file).name.casefold()
        folded = file.casefold()
        if name not in text:
            continue
        if "/" in file and re.search(rf"(?<![\w/.-]){re.escape(folded)}(?![\w/])", text):
            matched.add(label)
        for token in re.findall(rf"[^\s()<>\[\]\"']*{re.escape(name)}(?![\w/])", text):
            if referring_file:
                target = Path(referring_file).parent / token
                if os.path.abspath(target).casefold() == os.path.abspath(source["path"]).casefold():
                    matched.add(label)
            if token == name and len({t["path"] for t in tables
                                      if Path(t.get("workbook", t["label"])).name.casefold() == name}) == 1:
                matched.add(label)
    return matched


def _words(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def _document_text(doc):
    """Include Markdown fields such as data_files and headings, excluding internal field names."""
    parts = [doc["text"]]
    for key, value in doc.get("metadata", {}).items():
        if key.startswith("frontmatter.") or key == "heading_path":
            parts.extend(map(str, value if isinstance(value, list) else [value]))
    return "\n".join(parts)


def linked_tables(question, tables, documents):
    """Return labels and the reason for each link. Do not infer SQL joins."""
    reasons = {label: ["named in question"] for label in references(question, tables)}
    if len(reasons) > 1:
        # Several tabs can share the same workbook name. Use a sheet name or
        # a unique column to narrow that workbook, never another file.
        choices = [s for s in tables if s["label"] in reasons]
        if len({s["path"] for s in choices}) == 1:
            return rank_tables(question, choices) or reasons
    if reasons or re.search(r"\.(csv|xlsx|xlsm|json|ndjson|jsonl|xml|xsd)\b", question, re.I):
        return reasons
    for source in tables:
        binding = source.get("binding")
        if binding and re.search(rf"\b{re.escape(binding['table'])}\b", question, re.I):
            reasons[source["label"]] = ["table named in question"]
    if reasons:
        return reasons

    families = [s for s in tables if s.get("binding", {}).get("family_catalog")]
    if families and (grouped_question(question) or re.search(r"\bdimensions?\b", question, re.I)):
        return {s["label"]: ["mapped product families and reporting cells"] for s in families}
    if grouped_question(question) and any(map(is_schema, tables)):
        return {}  # business groupings need the family dataset. Documents can still answer.

    # A member label is usually absent from the file name and SQL headers.
    # Respect explicit file/table choices above and never guess between schemas.
    if schema_search(question):
        schemas = [source for source in tables if is_schema(source)]
        if schemas:
            return rank_tables(question, schemas) or {
                source["label"]: ["XSD member search"] for source in schemas}

    ranked = rank_tables(question, tables)
    # Explicit filenames and table names win. Then try an unambiguous human description.
    if len(ranked) == 1 and any(s.startswith(("source name", "description")) for s in next(iter(ranked.values()))):
        return ranked
    passages = [(_document_text(doc), doc) for doc in documents]
    for text, doc in passages:
        for label in references(text, tables, doc.get("source")):
            reasons.setdefault(label, []).append("file reference in " + doc["source_file"])
        for source in tables:
            if doc.get("source") in source.get("binding", {}).get("links", []):
                reasons.setdefault(source["label"], []).append("linked to " + doc["source_file"])
    if reasons or any(re.search(r"\.(csv|xlsx|xlsm|json|ndjson|jsonl|xml|xsd)\b", text, re.I) for text, _ in passages):
        return reasons

    # Require two shared field names plus a concrete question predicate. A lone
    # generic field such as "date" is insufficient to link unrelated documents.
    for source in tables:
        names = names_for(source)
        try:
            plan = infer_lookup(question, names)
        except ValueError:
            continue
        if not plan:
            continue
        for passage, doc in passages:
            text = " " + _words(passage) + " "
            shared = [name for name in names if _words(name) and f" {_words(name)} " in text]
            if len(shared) >= 2 and set(plan.equals).intersection(shared):
                reason = f"headers in {doc['source_file']}: {', '.join(shared[:6])}"
                reasons.setdefault(source["label"], []).append(reason)
    if reasons:
        return reasons
    if ranked and (not documents or any(len(r) > 1 or ", " in r[0] for r in ranked.values())):
        return ranked
    if len(tables) == 1 and not documents and re.search(r"(?i)\b(rows|records|entries)\b", question):
        return {tables[0]["label"]: ["only data file"]}
    return {}


def table_evidence(tables, question, documents, plans, filters, limit):
    """Resolve included sources, query rows and keep provenance with each result."""
    if not tables:
        return []
    labels = {s["label"] for s in tables}
    if plans and not set(plans).issubset(labels):
        raise ValueError("Include the data file in Manage indexes first.")
    eligible = [s for s in tables if s["label"] in filters.fields.get("source", labels)
                and ("sql_table" if s.get("binding") else "csv_large") in filters.fields.get(
                    "source_type", ["sql_table", "csv_large"])]
    links = (linked_tables(question, eligible, documents) if plans is None
             else {label: ["explicit selection"] for label in plans})
    if plans is None and len(links) > MAX_AUTO_TABLES:
        links = dict(list(links.items())[:MAX_AUTO_TABLES])  # ranked order. Naming a file narrows it further
    rows = []
    for source in tables:
        label = source["label"]
        if label not in links:
            continue
        kind = "sql_table" if source.get("binding") else "csv_large"
        if (label not in filters.fields.get("source", labels)
                or kind not in filters.fields.get("source_type", [kind])
                or ("revision" in filters.fields and checksum(Path(source["path"])) not in filters.fields["revision"])):
            if plans:
                raise ValueError("Table selection conflicts with the source filters.")
            continue
        path = Path(source["path"])
        binding = source.get("binding")
        names = names_for(source)
        terms = source_terms(question, source)
        plan = plans[label] if plans else None
        if binding and binding.get("family_catalog") and (plan is None or plan == CSVQuery()):
            plan = family_query(terms, binding["family_catalog"])
            if plan:
                links[label].append("all matching cells checked against XSD paths")
        if is_schema(source) and grouped_question(terms) and (plan is None or plan == CSVQuery()):
            continue
        if is_schema(source) and (plan is None or plan == CSVQuery()):
            search = schema_search(terms)
            if search:
                plan = search
                links[label].append("matched schema label or key")
        if plan is None:
            try:
                plan = infer_lookup(terms, names)
            except ValueError:
                if plans:
                    raise
                continue  # an unsupported calculation. The row text in the documents still answers
        if plan is None and re.search(r"(?i)\b(list|show|preview)\b", question) and not re.search(
                r"(?i)\b(for|with|where|between|during)\b|[=<>]", question):
            plan = CSVQuery()
        if plan is None:
            continue
        remaining = min(limit, 8) - len(rows)
        if remaining < 1:
            break
        revision = binding["digest"] if binding else checksum(path)
        if binding:
            result = query_table(binding, plan, remaining)
        else:
            result = query_csv(path, plan, remaining)
        if checksum(path) != revision:
            raise ValueError("Data changed while reading. Refresh your sources.")
        if not result and isinstance(plan, SchemaSearch):
            continue
        if not result:
            if plans:
                raise ValueError(f"No matching rows in {label}. Check exact filter values.")
            continue
        for row in result:
            row["metadata"]["linked_by"] = list(dict.fromkeys(links[label]))
            row["metadata"]["description"] = description_for(source)
            row["metadata"]["query_source"] = label
            row["metadata"]["query_mode"] = "manual" if plans else "automatic"
            row["source_file"] = label
            row["local_location"] = row["location"]
            row["location"] = f"{label}::{row['location']}"
            row["source"] = str(path)
            row["metadata"]["numeric_policy"] = "Plain decimal, 28+10 digits, half-even average, empty cells excluded"
            row["metadata"]["linked_by"] = sorted(row["metadata"]["linked_by"])
            rows.extend(pin([row], revision))
    return rows
