"""Exact lookup for a form cell: what it is, how it is calculated and what depends on it.

Any table with `report` and `cell` columns takes part, in every dataset searched. So an organisation's own logic
file (report, cell, and whatever columns describe it) is picked up by adding it to a workspace. No model is involved.
"""

import re
from pathlib import Path

from ..evidence import pin
from ..tables.storage import checksum
from .store import connect

CELL = r"[A-Z]{1,3}[0-9]{1,5}"
MAX_CELLS = 4          # cells answered in one question
MAX_RELATED = 30       # input and dependent cells listed for each
MAX_VALUE = 300
LABELS = ("label", "row_label")
FIELDS = {"report_name": "Report name", "section": "Section", "row_label": "Row label", "column_header": "Column header",
          "label": "Label", "xml_element": "XML element", "xml_path": "XML path", "in_xsd": "Defined in XSD",
          "data_type": "Data type", "dimensions": "Dimensions (codes)", "dimensions_readable": "Dimensions",
          "rule_ids": "Validation rules", "glossary_terms": "Glossary terms", "formula": "Formula"}


def formula_refs(formula: str) -> list[tuple[str, int, int]]:
    """`=SUM(C8:C18)+C19` -> [("C", 8, 18), ("C", 19, 19)]. References to other sheets are skipped."""
    found = []
    for match in re.finditer(r"(?<![A-Z!$_])\$?([A-Z]{1,3})\$?([0-9]+)(?::\$?([A-Z]{1,3})\$?([0-9]+))?", formula.upper()):
        column, start, other, end = match.groups()
        if other and other != column:  # a block across columns: keep its corners
            found += [(column, int(start), int(start)), (other, int(end), int(end))]
        else:
            found.append((column, int(start), int(end or start)))
    return found


def mentions(refs, cell: str) -> bool:
    column, row = re.match(r"([A-Z]+)([0-9]+)", cell).groups()
    return any(c == column and low <= int(row) <= high for c, low, high in refs)


def asked(question: str, reports: set[str]) -> tuple[list[str], list[str]]:
    """Return (report codes, cell addresses) named in the question. Empty cells means it is not a cell question."""
    text = question.upper()
    known = {r.upper(): r for r in reports}
    pairs = re.findall(rf"\b([A-Z][A-Z0-9_]*)\s*[!]\s*({CELL})\b", text)
    named = [code for code, _ in pairs] + re.findall(r"\b(?:REPORT|FORM)\s*[=:]?\s*([A-Z][A-Z0-9_]*)", text)
    cells = [cell for _, cell in pairs]
    for group in re.findall(rf"\bCELLS?\s*[=:]?\s*({CELL}(?:\s*(?:,|AND|&)\s*{CELL})*)", text):
        cells += re.findall(CELL, group)
    tokens = re.findall(r"\b[A-Z][A-Z0-9_]*\b", text)
    named = [n for n in named if n in known]
    if not named and cells:
        named = [t for t in tokens if t in known and t not in cells]
    return [known[n] for n in dict.fromkeys(named)], list(dict.fromkeys(cells))[:MAX_CELLS]


def _cell_tables(sources):
    for source in sources:
        db = connect(source.tables)
        for table in source.tables:
            columns = [c[0] for c in db.execute(f'DESCRIBE "{table.name}"').fetchall()]
            lower = {c.lower(): c for c in columns}
            if "report" in lower and "cell" in lower:
                name = f"{source.dataset}/{table.name}" if source.dataset else table.name
                yield db, table, name, columns, lower


def _show(value) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= MAX_VALUE else text[:MAX_VALUE] + "…"


def cell_evidence(question: str, sources) -> list[dict]:
    if not re.search(rf"\b{CELL}\b", question.upper()):
        return []
    tables = list(_cell_tables(sources))
    if not tables:
        return []
    reports = {str(r[0]) for db, t, _, _, low in tables
               for r in db.execute(f'SELECT DISTINCT "{low["report"]}" FROM "{t.name}"').fetchall() if r[0]}
    named, cells = asked(question, reports)
    if not cells:
        return []
    lines, used = [], []

    def rows_for(db, table, low, report, cell=None):
        sql = f'SELECT * FROM "{table.name}" WHERE upper("{low["report"]}") = upper(?)'
        args = [report]
        if cell:
            sql, args = sql + f' AND upper("{low["cell"]}") = ?', args + [cell]
        cursor = db.execute(sql, args)
        names = [d[0] for d in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    for cell in cells:
        wanted = named or sorted({str(r[0]) for db, t, _, _, low in tables for r in db.execute(
            f'SELECT DISTINCT "{low["report"]}" FROM "{t.name}" WHERE upper("{low["cell"]}") = ?', [cell]).fetchall()})
        if not named and len(wanted) > 1:
            lines.append(f"Cell {cell} exists in {len(wanted)} reports: {', '.join(wanted)}. "
                         "Name the report to see its logic.")
            used += [name for _, _, name, _, _ in tables]
            continue
        for report in wanted:
            found, labels, formulas = [], {}, {}
            for db, table, name, _, low in tables:
                for row in rows_for(db, table, low, report):
                    address = str(row[low["cell"]]).upper()
                    for key in LABELS:
                        if key in low and row[low[key]]:
                            labels.setdefault(address, str(row[low[key]]))
                    if "formula" in low and row[low["formula"]]:
                        formulas[address] = str(row[low["formula"]])
                for row in rows_for(db, table, low, report, cell):
                    used.append(name)
                    # One field per line, with a plain name: a small model misses a field buried in a long line.
                    found.append(f"- From {name}:")
                    found += [f"  - {FIELDS.get(k.lower(), k)}: {_show(v)}" for k, v in row.items()
                              if v not in (None, "") and k.lower() not in ("report", "cell")]
            if not found:
                lines.append(f"Cell {cell} of report {report} was not found in any table.")
                continue
            lines.append(f"Cell {cell} of report {report}")
            lines += found
            if cell in formulas:
                refs = formula_refs(formulas[cell])
                inputs = sorted((a for a in set(labels) | set(formulas) if a != cell and mentions(refs, a)),
                                key=lambda a: (a.rstrip("0123456789"), int(re.search(r"[0-9]+$", a)[0])))
                lines.append(f"Calculated as {formulas[cell]}. Input cells:")
                lines += [f"- {a}: {labels.get(a, 'no label recorded')}"
                          + (f" (itself {formulas[a]})" if a in formulas else "") for a in inputs[:MAX_RELATED]]
                if len(inputs) > MAX_RELATED:
                    lines.append(f"- and {len(inputs) - MAX_RELATED} more input cells")
            else:
                lines.append("No formula is recorded for this cell.")
            users = sorted(a for a, f in formulas.items() if a != cell and mentions(formula_refs(f), cell))
            lines.append("Used by: " + ("; ".join(f"{a} {labels.get(a, '')} {formulas[a]}".replace("  ", " ")
                                                   for a in users[:MAX_RELATED]) or "no formula in this report"))
    if not used:
        return []
    what = ", ".join(cells) + (f" {', '.join(named)}" if named else "")
    label = f"Cell lookup {what}"
    text = "\n".join(lines)
    first = tables[0][1]
    row = {
        "location": f"{label}::cell", "local_location": "cell", "page": None, "chunk": 1, "part": 1,
        "chunk_id": f"cell:{what}", "text": text, "source_type": "sql_table", "source_connector": "sql_table",
        "source_file": label, "source": first.source, "revision": checksum(Path(first.file)),
        "chunking_strategy": "cell lookup", "chunking_version": "cell-v1",
        "metadata": {"operation": "cell lookup", "table": ", ".join(dict.fromkeys(used)),
                     "rows": len(lines)},
        "heading_path": [], "semantic": None, "lexical": None, "acronym": None, "score": 1.0,
    }
    return pin([row], row["revision"])
