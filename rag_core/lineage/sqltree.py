"""Read the shape of a query from its syntax tree (DuckDB's parser): sources, joins, filters, grouping, outputs."""

from __future__ import annotations

import copy
import json

import duckdb


def _parse(db, sql: str) -> dict:
    return json.loads(db.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()[0])


class _Printer:
    """Turn one expression node back into SQL text."""

    def __init__(self, db):
        self.db, self.shell = db, _parse(db, "SELECT 1")

    def __call__(self, expression) -> str:
        shell = copy.deepcopy(self.shell)
        shell["statements"][0]["node"]["select_list"] = [expression]
        try:
            text = self.db.execute("SELECT json_deserialize_sql(?::JSON)", [json.dumps(shell)]).fetchone()[0]
        except duckdb.Error:
            return "(unreadable expression)"
        return text.removeprefix("SELECT ")


def _split_and(node):
    if node and node.get("type") == "CONJUNCTION_AND":
        return [part for child in node["children"] for part in _split_and(child)]
    return [node] if node else []


def analyse(sql: str) -> dict:
    """`{"ok": False, "error": …}` when the parser cannot read this SQL dialect."""
    db = duckdb.connect()
    try:
        tree = _parse(db, sql.strip().rstrip(";"))
        if tree.get("error"):
            return {"ok": False, "error": str(tree.get("error_message", "not a SELECT statement"))[:200]}
        show = _Printer(db)
        out = {"reads": [], "joins": [], "filters": [], "group_by": [], "outputs": [], "steps": []}
        steps = set()

        def add(key, value):
            if value and value not in out[key]:
                out[key].append(value)

        def table(node):
            kind = node.get("type")
            if kind == "BASE_TABLE":
                add("reads", ".".join(p for p in (node.get("schema_name"), node.get("table_name")) if p))
            elif kind == "JOIN":
                table(node["left"])
                table(node["right"])
                right = node["right"].get("table_name") or node["right"].get("alias") or "subquery"
                using = node.get("using_columns")
                on = (show(node["condition"]) if node.get("condition") else
                      "USING " + ", ".join(using) if using else "")
                add("joins", f"{node.get('join_type', 'INNER')} JOIN {right}" + (f" ON {on}" if on else ""))
            elif kind == "SUBQUERY":
                query(node["subquery"]["node"])

        def expressions(node):
            """Subqueries can hide inside any expression."""
            if isinstance(node, dict):
                if node.get("class") == "SUBQUERY":
                    query(node["subquery"]["node"])
                for value in node.values():
                    expressions(value)
            elif isinstance(node, list):
                for value in node:
                    expressions(value)

        def query(node, outer=False):
            for entry in node.get("cte_map", {}).get("map", []):
                steps.add(entry["key"])
                add("steps", entry["key"])
                query(entry["value"]["query"]["node"] if "query" in entry["value"] else entry["value"]["query_node"])
            if node.get("type") == "SET_OPERATION_NODE":
                for child in node.get("children") or [node.get("left"), node.get("right")]:
                    query(child, outer)
                return
            if source := node.get("from_table"):
                table(source)
            for part in _split_and(node.get("where_clause")):
                add("filters", show(part))
            for part in _split_and(node.get("having")):
                add("filters", "HAVING " + show(part))
            for part in node.get("group_expressions") or []:
                add("group_by", show(part))
            if outer:
                for part in node.get("select_list") or []:
                    add("outputs", show(part))
            expressions([node.get("select_list"), node.get("where_clause")])

        query(tree["statements"][0]["node"], outer=True)
        out["reads"] = [t for t in out["reads"] if t not in steps]
        return {"ok": True, **out}
    except (duckdb.Error, KeyError, TypeError, ValueError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"}
    finally:
        db.close()
