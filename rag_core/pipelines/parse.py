"""Read one job file. Pure functions, no database and no model; credentials never leave this module."""

import json
import re
from pathlib import Path

# Names seen in real files, mapped to the canonical spelling. Files that use an alias are reported as issues.
ALIASES = {
    "derivedDfPipelineMappingMP": "derivedDfPipelineMappingMap",
    "derivedDfPipelineJoinSrcMap": "derivedDfPipelineJoiSrcMap",
    "tgtDFsOptionMP": "tgtDFsOptionsMP",
}
CANONICAL = ("variablesMP", "connectionDetailsMP", "srcDFsOptionsMP", "derivedDfPipelineMappingMap",
             "derivedDfPipelineMapSrcMap", "derivedDfPipelineJoiSrcMap", "derivedDfPipelineSqlSrcMap",
             "sourceDfPipeline", "derivedDfPipeline", "outputDfPipeline", "tgtDFsMP", "tgtDFsOptionsMP", "auditTrailMP")
SECRET_KEYS = {"user", "username", "password", "passwd", "pwd", "secret", "token", "apikey"}
KEYWORDS = {"case", "when", "then", "else", "end", "and", "or", "not", "null", "in", "is", "as", "true", "false",
            "like", "between", "distinct", "over", "by", "partition", "order", "desc", "asc", "select", "from",
            "where", "interval", "day", "month", "year", "int", "double", "string", "date", "decimal"}
DOTTED = re.compile(r"\b([A-Za-z_]\w*)\.([A-Za-z_]\w*)\b(?!\s*\()")
BARE = re.compile(r"\b([a-z_][a-z0-9_]*)\b(?!\s*[(\w.'])")
SQL_TABLE = re.compile(r"\b(?:from|join)\s+([A-Za-z_][\w.]*)(?:\s+(?:as\s+)?([A-Za-z_]\w*))?", re.I)
SQL_STOP = {"on", "where", "group", "order", "left", "right", "inner", "outer", "full", "cross", "join", "union",
            "limit", "having", "semi", "anti", "using", "select"}


def is_job_file(path: Path) -> bool:
    """A job file has the two defining keys. Decided by reading the keys, never by guessing from the name."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and "derivedDfPipeline" in data and "sourceDfPipeline" in data


def pairs(entries) -> dict[str, dict]:
    """[{ID, Options:[{key, value?}]}] -> {ID: {"values": {key: value}, "keys": [keys without value]}}"""
    found = {}
    for entry in entries or []:
        options = entry.get("Options", [])
        found[str(entry["ID"])] = {
            "values": {o["key"]: o["value"] for o in options if "value" in o},
            "keys": [o["key"] for o in options if "value" not in o],
        }
    return found


def split_top_level(text: str) -> list[str]:
    """Split a SELECT list on commas that are not inside brackets or quotes."""
    parts, depth, quote, start = [], 0, "", 0
    for i, ch in enumerate(text):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    return [p for p in parts + [text[start:].strip()] if p]


def select_list(sql: str) -> str:
    """The text between the outermost SELECT and its FROM."""
    lower, depth, start = sql.lower(), 0, None
    for match in re.finditer(r"\(|\)|\bselect\b|\bfrom\b", lower):
        token = match.group(0)
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        elif token == "select" and depth == 0 and start is None:
            start = match.end()
        elif token == "from" and depth == 0 and start is not None:
            return sql[start:match.start()]
    return ""


def sql_aliases(sql: str) -> dict[str, str]:
    """{alias or table: table} for every FROM/JOIN in a query."""
    found = {}
    for table, alias in SQL_TABLE.findall(sql):
        found[table] = table
        if alias and alias.lower() not in SQL_STOP:
            found[alias] = table
    return found


def sql_columns(sql: str) -> list[dict]:
    """One row per output column of a SELECT: name, expression, referenced `table.column` pairs."""
    aliases, rows = sql_aliases(sql), []
    for item in split_top_level(select_list(sql)):
        if item.strip() == "*" or item.strip().endswith(".*"):
            continue
        named = re.search(r"\bas\s+([A-Za-z_]\w*)\s*$", item, re.I)
        name = named[1] if named else re.split(r"[.\s]", item.strip())[-1]
        expression = item[:named.start()].strip() if named else item.strip()
        refs = [f"{aliases.get(a, a)}.{c}" for a, c in DOTTED.findall(expression)]
        tables = list(dict.fromkeys(aliases.values()))
        if not refs and len(tables) == 1:  # bare columns of a single-table query belong to that table
            refs = [f"{tables[0]}.{w}" for w in BARE.findall(expression) if w not in KEYWORDS]
        rows.append({"output_column": name, "expression": expression, "source_columns": list(dict.fromkeys(refs))})
    return rows


def expression_column(text: str) -> dict:
    """`col(df.x).alias(y)` / `expr(a - b).alias(c)` -> name, kind, expression, referenced columns."""
    kind = "col" if text.startswith("col(") else "expr" if text.startswith("expr(") else "other"
    alias = re.search(r"\.alias\(([^)]*)\)\s*$", text)
    body = text[text.index("(") + 1:alias.start() if alias else None] if kind != "other" else text
    body = body.rstrip()
    body = body[:-1] if body.endswith(")") and body.count("(") < body.count(")") else body
    refs = [f"{a}.{c}" for a, c in DOTTED.findall(body)]
    if not refs and kind == "expr":
        refs = [w for w in BARE.findall(body) if w not in KEYWORDS]
    name = alias[1].strip() if alias else (body.rsplit(".", 1)[-1] if kind == "col" else body)
    return {"output_column": name, "kind": kind, "expression": body.strip(), "source_columns": list(dict.fromkeys(refs)),
            "is_rename": kind == "col" and bool(refs) and refs[0].rsplit(".", 1)[-1] != name}


def redact_url(url: str) -> str:
    """Drop `user:password@` and `?password=...` from a connection string."""
    url = re.sub(r"//[^/@]+@", "//", url)
    return re.sub(r"([?;&](?:user|username|password|pwd)=)[^&;]*", r"\1***", url, flags=re.I)


def normalise(raw: dict) -> tuple[dict, list[str]]:
    """Canonical key names, plus a list of the aliases and unknown keys that were found."""
    issues, clean = [], {}
    for key, value in raw.items():
        canon = ALIASES.get(key, key)
        if canon != key:
            issues.append(f"uses '{key}' instead of '{canon}'")
        if canon not in CANONICAL:
            issues.append(f"unknown key '{key}'")
            continue
        if canon in clean:  # both spellings present: keep both lists
            value = clean[canon] + value
        clean[canon] = value
    return clean, issues


def query_tables(query: str) -> list[str]:
    return list(dict.fromkeys(t for t, _ in SQL_TABLE.findall(query)))


def parse_job(path: Path, module: str) -> dict:
    """One job file -> {"job", "sources", "steps", "columns", "edges", "tables", "issues"} (lists of dict rows)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    data, issues = normalise(raw)
    job = path.stem
    variables = pairs(data.get("variablesMP"))
    job_id, variable_values = next(iter(variables.items()), ("", {"values": {}}))
    connections = {cid: v["values"] for cid, v in pairs(data.get("connectionDetailsMP")).items()}
    src_options = pairs(data.get("srcDFsOptionsMP"))
    types = {k: v["values"].get("type", "") for k, v in pairs(data.get("derivedDfPipeline")).items()}
    mapsrc = {k: v["values"].get("source", "") for k, v in pairs(data.get("derivedDfPipelineMapSrcMap")).items()}
    joins = {k: v["values"] for k, v in pairs(data.get("derivedDfPipelineJoiSrcMap")).items()}
    sqlsrc = {k: v["keys"] for k, v in pairs(data.get("derivedDfPipelineSqlSrcMap")).items()}
    mappings: dict[str, dict[str, list[str]]] = {}
    for entry_id, entry in pairs(data.get("derivedDfPipelineMappingMap")).items():
        step, _, part = entry_id.partition(".")
        mappings.setdefault(step, {})[part or "columns"] = entry["keys"]
    base = {"module": module, "job": job}
    out = {"sources": [], "steps": [], "columns": [], "edges": [], "tables": [], "issues": issues}
    secret_connections = set()

    for src in data.get("sourceDfPipeline", []):
        options = {o["key"]: o.get("value") for o in src["Options"]}
        opt = src_options.get(f"{options.get('source')}.OPTIONS", {"values": {}})["values"]
        query = str(opt.get("query", ""))
        tables_read = query_tables(query) if query else [str(opt["dbtable"])] if "dbtable" in opt else (
            [str(opt["path"])] if "path" in opt else [])
        conn = connections.get(str(options.get("connection")), {})
        if any(k.lower() in SECRET_KEYS for k in conn):
            secret_connections.add(str(options.get("connection")))
        where = re.search(r"\bwhere\b(.*)$", query, re.I | re.S)
        out["sources"].append({**base, "df": str(src["ID"]), "kind": options.get("type", ""),
                               "connection_id": options.get("connection", ""), "driver": conn.get("driver", ""),
                               "url": redact_url(conn.get("url", "")), "read_as": "query" if query else "table" if tables_read else "",
                               "query": query, "filter": where[1].strip() if where else "",
                               "tables_read": "; ".join(tables_read)})
        for table in tables_read:
            out["tables"].append({**base, "table": table, "role": "read", "df": str(src["ID"]), "format": options.get("type", "")})
            out["edges"].append({**base, "from_node": table, "to_node": str(src["ID"]), "edge_type": "reads"})

    for step_id, kind in types.items():
        parts = mappings.get(step_id, {})
        join = joins.get(step_id, {})
        inputs = ([join[k] for k in ("sourceA", "sourceB") if k in join] or sqlsrc.get(step_id)
                  or ([mapsrc[step_id]] if mapsrc.get(step_id) else []))
        sql_text = " ".join(parts.get("query", []))
        out["steps"].append({
            **base, "step": step_id, "type": kind, "inputs": "; ".join(map(str, inputs)),
            "join_type": join.get("joinType", ""),
            "join_condition": " OR ".join(parts.get("joinExpression", [])),
            "filter": " AND ".join(parts.get("srcFilter", [])),
            "filter_a": " AND ".join(parts.get("srcAFilter", [])), "filter_b": " AND ".join(parts.get("srcBFilter", [])),
            "group_by": ", ".join(parts.get("groupBy", [])), "sort": ", ".join(parts.get("sort", [])),
            "sql": sql_text, "n_inputs": len(inputs)})
        for position, source in enumerate(inputs):
            role = {0: "A", 1: "B"}.get(position, str(position)) if kind in {"join", "union"} else "input"
            out["edges"].append({**base, "from_node": str(source), "to_node": step_id, "edge_type": f"{kind}_{role}"})
        for part, label in (("columns", "map"), ("agg", "agg"), ("sourceA", "union_a"), ("sourceB", "union_b")):
            for text in parts.get(part, []):
                column = expression_column(text)
                out["columns"].append({**base, "step": step_id, "step_type": kind, "part": label, **column,
                                       "source_columns": "; ".join(column["source_columns"]), "input_df": inputs[0] if inputs else ""})
        for column in sql_columns(sql_text) if sql_text else []:
            out["columns"].append({**base, "step": step_id, "step_type": kind, "part": "sql", "kind": "sql", "is_rename": False,
                                   **column, "source_columns": "; ".join(column["source_columns"]), "input_df": inputs[0] if inputs else ""})

    formats = {k.split(".")[0]: v["keys"][0] for k, v in pairs(data.get("tgtDFsMP")).items() if k.endswith(".FORMAT") and v["keys"]}
    targets = {k.split(".")[0]: v["keys"][0] for k, v in pairs(data.get("tgtDFsMP")).items() if k.endswith(".TABLE") and v["keys"]}
    target_options = {k.split(".")[0]: v["values"] for k, v in pairs(data.get("tgtDFsOptionsMP")).items()}
    for entry in data.get("outputDfPipeline", []):
        options = {o["key"]: o.get("value") for o in entry["Options"]}
        target = str(options.get("target", ""))
        name = targets.get(target, "")
        if not name:
            issues.append(f"output {entry['ID']} has no table for target {target}")
        out["tables"].append({**base, "table": name or f"target {target}", "role": "write", "df": str(entry["ID"]),
                              "format": formats.get(target, options.get("type", "")),
                              "mode": target_options.get(target, {}).get("mode", "")})
        out["edges"].append({**base, "from_node": str(entry["ID"]), "to_node": name or f"target {target}", "edge_type": "writes"})

    known = set(types) | {s["df"] for s in out["sources"]}
    for edge in out["edges"]:
        if edge["edge_type"] not in {"reads", "writes"} and edge["from_node"] not in known:
            issues.append(f"step {edge['to_node']} reads unknown input '{edge['from_node']}'")
    out["job_row"] = {**base, "job_id": job_id, "variables": json.dumps(variable_values["values"], sort_keys=True),
                      "n_sources": len(out["sources"]), "n_steps": len(out["steps"]),
                      "n_columns": len(out["columns"]), "n_outputs": len(data.get("outputDfPipeline", [])),
                      "credentials_removed": len(secret_connections), "issues": "; ".join(dict.fromkeys(issues))}
    return out
