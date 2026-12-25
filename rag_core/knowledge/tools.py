"""Agent tools over the knowledge layer: one function per tool, each returning evidence rows in the app's format.

Each tool runs inside a tracing span (kind "tool"), so the live trace shows which layer produced which part of an
answer: find_cell (taxonomy), get_definition (ontology), get_cell_value (semantic layer), get_lineage (facts graph).
Rows are pinned to a checksum of the files they read, as impact_evidence does. No model is involved.

    find_cell_tool(form="", row="", column="", table="", address="", query="")
    get_definition_tool(cell_id)
    get_cell_value_tool(cell_id, report_date=None)
    get_lineage_tool(cell_id, report_date=None, mask=True)
    run_tool(name, text)          # the same tools from one line of text, for the agent harness (KL-6)
"""

from __future__ import annotations

from pathlib import Path
import re

from .. import tracing
from ..evidence import pin
from ..index_cache import digest
from ..tables.storage import checksum
from .common import FORMULAS, METRICS, ONTOLOGY, SYNTHETIC, TAXONOMY, KnowledgeError, relative, split_cell_id
from .graph import get_lineage
from .ontology import get_definition
from .semantic import get_cell_value
from .taxonomy import find_cell

TOOL_NAMES = ("find_cell", "get_definition", "get_cell_value", "get_lineage")
DESCRIPTIONS = {
    "find_cell": "Which cell a form, row, column and table mean (or a MAS address such as B2_2_I J9). Never guesses.",
    "get_definition": "Meaning of one cell and the MAS rules that govern it, with sources, and the totals it feeds.",
    "get_cell_value": "The figure for one cell, computed by DuckDB from the registered metric; shows SQL and status.",
    "get_lineage": "The deposits and customers that make up one cell's figure, amounts adding up to the value.",
}
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _revision(paths) -> str:
    return digest("|".join(checksum(Path(p)) for p in paths))


def _data_files(data_dir: Path) -> list[Path]:
    return sorted(p for p in Path(data_dir).glob("*") if p.suffix in {".csv", ".yaml"})


def _row(operation: str, key: str, text: str, source: Path, metadata: dict) -> dict:
    label = f"Knowledge layer · {operation} {key}".strip()
    return {
        "location": f"{label}::{operation}", "local_location": operation, "page": None, "chunk": 1, "part": 1,
        "chunk_id": f"knowledge:{operation}:{key}", "text": text, "source_type": "sql_table",
        "source_connector": "sql_table", "source_file": label, "source": relative(source),
        "chunking_strategy": operation, "chunking_version": "knowledge-v1",
        "metadata": {"operation": operation, **metadata},
        "heading_path": [], "semantic": None, "lexical": None, "acronym": None, "score": 1.0,
    }


def _cell_lines(cell: dict) -> list[str]:
    return [f"Cell {cell['cell_id']} · {cell['form']} · {cell['report_name']}",
            f"- Row: {cell['row_label']}", f"- Column: {cell['column_header']}",
            f"- Table: {cell['table']['residency']}, {cell['table']['currency']}",
            f"- XML element: {cell['xml_element']} ({cell['data_type']})",
            f"- Dimensions: {cell['dimensions_readable']}",
            f"- Validation rules: {cell['rule_ids'] or '[TODO] none in our data'}",
            f"- Source: {cell['source']}"]


def find_cell_tool(form: str = "", row: str = "", column: str = "", table: str = "", address: str = "",
                   query: str = "") -> list[dict]:
    with tracing.span("knowledge.find_cell", "tool", form=form, row=row, column=column, table=table,
                      address=address, query=query) as span:
        result = find_cell(form, row, column, table, address=address, query=query)
        if result["status"] == "found":
            lines = _cell_lines(result["cell"])
            key = result["cell"]["cell_id"]
        else:
            lines = [result["message"]] + [
                f"- {c['cell_id']}: {c['row_label']} × {c['column_header']} · {c['table']['residency']}, "
                f"{c['table']['currency']}" for c in result["candidates"]]
            key = result["status"]
        lines.insert(0, f"find_cell: {result['status']}. {result['message']}" if result["status"] == "found" else
                     f"find_cell: {result['status']}.")
        span.set(status=result["status"], cell=result["cell"]["cell_id"] if result["cell"] else "",
                 candidates=[c["cell_id"] for c in result["candidates"]])
        rows = [_row("find_cell", key, "\n".join(lines), TAXONOMY,
                     {"table": "taxonomy", "rows": 1 if result["cell"] else len(result["candidates"]),
                      "status": result["status"], "cell_id": result["cell"]["cell_id"] if result["cell"] else "",
                      "candidates": [c["cell_id"] for c in result["candidates"]]})]
        return pin(rows, _revision([TAXONOMY]))


def get_definition_tool(cell_id: str) -> list[dict]:
    with tracing.span("knowledge.get_definition", "tool", cell=cell_id) as span:
        d = get_definition(cell_id)
        if d["kind"] == "formula":
            lines = [f"Cell {d['cell_id']} is a total on the form: {d['label']} = {d['formula']}",
                     "Inputs: " + ", ".join(d["inputs"])]
        else:
            lines = _cell_lines(d["cell"])
            if d["filters"]:
                lines.append("- Stands for: " + ", ".join(f"{k} = {v if v is not None else 'any'}"
                                                         for k, v in d["filters"].items()))
            if d["mapping_gap"]:
                lines.append(f"- Mapping gap: {d['mapping_gap']}")
            if d["note"]:
                lines.append(f"- Note: {d['note']}")
            lines.append(f"Rules that govern it ({len(d['rules'])}):")
            for rule in d["rules"]:
                lines.append(f"- {rule['id']} {rule['title']}: {rule['rule']} [effective {rule['effective_date']}, "
                             f"{rule['provenance']}, reviewed: {str(rule['reviewed']).lower()}"
                             + (f", refines {rule['refines']}" if rule.get("refines") else "") + "]")
                for source in rule["sources"]:
                    where = f"  - Source: {source['title']}, {source['location']}"
                    if source.get("quote"):
                        where += f": “{' '.join(source['quote'].split())}”"
                    if source.get("note"):
                        where += f" ({source['note']})"
                    lines.append(where)
        lines.append("Feeds: " + ("; ".join(f"{f['cell_id']} {f['label']} {f['formula']}" for f in d["feeds"])
                                  or "no formula on the form"))
        span.set(kind=d["kind"], rules=[r["id"] for r in d["rules"]], feeds=[f["cell_id"] for f in d["feeds"]])
        rows = [_row("get_definition", d["cell_id"], "\n".join(lines), ONTOLOGY,
                     {"table": "ontology, taxonomy", "rows": len(d["rules"]), "cell_id": d["cell_id"],
                      "rules": [r["id"] for r in d["rules"]], "feeds": [f["cell_id"] for f in d["feeds"]]})]
        return pin(rows, _revision([ONTOLOGY, TAXONOMY, FORMULAS, METRICS]))


def get_cell_value_tool(cell_id: str, report_date: str | None = None, data_dir: Path = SYNTHETIC) -> list[dict]:
    with tracing.span("knowledge.get_cell_value", "tool", cell=cell_id, report_date=report_date or "") as span:
        r = get_cell_value(cell_id, report_date, data_dir=data_dir)
        lines = [f"Cell {r['cell_id']} on {r['report_date']}: {r['value']:,.6g} {r['unit']}",
                 f"- Metric: {r['metric']} (status {r['metric_status']}, version {r['metric_version']}, "
                 f"owner {r['metric_owner']})",
                 f"- Data: {r['data_dir']}" + (" (synthetic)" if r["synthetic"] else ""),
                 f"- Contributing records: {r['contributing_records']}",
                 f"- Computed by DuckDB with this SQL, built from the registry:\n{r['sql_display']}"]
        lines += [f"- Exception: {e['deposit_id']} of {e['customer_id']}: {e['reason']}" for e in r["exceptions"]]
        lines += [f"- Warning: {w}" for w in r["warnings"]]
        span.set(value=r["value"], metric=r["metric"], status=r["metric_status"], exceptions=len(r["exceptions"]),
                 sql=r["sql_display"])
        rows = [_row("get_cell_value", f"{r['cell_id']} {r['report_date']}", "\n".join(lines), METRICS,
                     {"table": "deposits, customers, fx_rates", "rows": r["contributing_records"],
                      "cell_id": r["cell_id"], "report_date": r["report_date"], "value": r["value"],
                      "metric": r["metric"], "metric_status": r["metric_status"],
                      "exceptions": len(r["exceptions"]), "sql": r["sql"]})]
        return pin(rows, _revision([METRICS, TAXONOMY, *_data_files(data_dir)]))


def get_lineage_tool(cell_id: str, report_date: str | None = None, mask: bool = True,
                     data_dir: Path = SYNTHETIC) -> list[dict]:
    with tracing.span("knowledge.get_lineage", "tool", cell=cell_id, report_date=report_date or "", mask=mask) as span:
        r = get_lineage(cell_id, report_date, mask=mask, data_dir=data_dir)
        lines = [f"Cell {r['cell_id']} on {r['report_date']}: {r['value']:,.6g} {r['unit']} from "
                 f"{len(r['contributors'])} deposit(s); contributions add up to {r['lineage_total']:,.6g} "
                 f"({'matches' if r['matches'] else 'DOES NOT MATCH'} the cell value)"]
        lines += [f"- {c['deposit']} held by {c['customer']} ({c['counterparty_type']}, {c['residency']}): "
                  f"{c['amount']:,.6g}" for c in r["contributors"]]
        lines.append("- Governed by: " + ", ".join(r["governed_by"]))
        lines.append(f"- Metric: {r['metric']} (status {r['metric_status']})"
                     + ("; customer names masked" if r["masked"] else ""))
        lines += [f"- Exception: {e['deposit_id']} of {e['customer_id']}: {e['reason']}" for e in r["exceptions"]]
        span.set(contributors=[c["deposit_id"] for c in r["contributors"]], total=r["lineage_total"],
                 matches=r["matches"], masked=mask)
        rows = [_row("get_lineage", f"{r['cell_id']} {r['report_date']}", "\n".join(lines), METRICS,
                     {"table": "facts graph (nodes, edges)", "rows": len(r["contributors"]), "cell_id": r["cell_id"],
                      "report_date": r["report_date"], "value": r["value"], "lineage_total": r["lineage_total"],
                      "matches": r["matches"], "masked": mask})]
        return pin(rows, _revision([METRICS, ONTOLOGY, TAXONOMY, *_data_files(data_dir)]))


def run_tool(name: str, text: str) -> list[dict]:
    """Run a tool from one line of text, as the agent harness passes it. Names are always masked from text."""
    date = DATE.search(text or "")
    if name == "find_cell":
        fields = dict(re.findall(r"(?i)\b(form|row|column|table|address)\s*[=:]\s*([^;|\n]+)", text or ""))
        if fields:
            return find_cell_tool(**{k.lower(): v.strip() for k, v in fields.items()})
        return find_cell_tool(query=text)
    parts = split_cell_id(text)
    if not parts:
        found = find_cell(query=text)
        if found["status"] != "found":
            raise KnowledgeError(found["message"])
        parts = (found["cell"]["report"], found["cell"]["cell"])
    key = f"{parts[0]}!{parts[1]}"
    if name == "get_definition":
        return get_definition_tool(key)
    if name == "get_cell_value":
        return get_cell_value_tool(key, date[1] if date else None)
    if name == "get_lineage":
        return get_lineage_tool(key, date[1] if date else None, mask=True)
    raise KnowledgeError(f"Unknown knowledge tool '{name}'. Choose one of {', '.join(TOOL_NAMES)}.")


__all__ = ["DESCRIPTIONS", "TOOL_NAMES", "find_cell_tool", "get_cell_value_tool", "get_definition_tool",
           "get_lineage_tool", "run_tool"]
