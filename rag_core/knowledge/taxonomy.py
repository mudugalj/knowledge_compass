"""Layer 1, taxonomy: which box does it go in?

find_cell resolves a form, row, column and table, written the way people write them ("B2 Annex 2", "fixed",
"natural persons", "residents, all currencies"), to rows of taxonomy.parquet. It also takes MAS's own address
("B2_2_I J9", "B2_2_I!J9"). It never guesses: when the words fit more than one cell it returns the candidates and
says which detail would tell them apart.
"""

from __future__ import annotations

import re

from .common import TAXONOMY, cell_id, overview_rows, relative, split_cell_id, taxonomy_index, taxonomy_rows

STOP = {"of", "which", "the", "and", "by", "in", "for", "to", "a", "an", "with", "on", "from", "table", "column",
        "row", "cell", "form", "report", "appendix", "annex", "part", "s", "000", "what", "is", "are", "how",
        "makes", "up", "make", "value", "number", "calculated", "explain", "me", "show", "give"}
SYNONYMS = {"fd": "fixed deposit", "fds": "fixed deposit", "individual": "natural person",
            "individuals": "natural person", "nbfi": "non bank financial institution",
            "pse": "public sector entity", "npish": "non profit institution serving individual family"}
ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V"}
MAX_CANDIDATES = 24
SCOPES = ("foreign_banks", "sg_consolidated", "sg_standalone", "sg_operations", "sg_overseas_subsidiaries",
          "sg_overseas_branches")
RESIDENCY = {"SingaporeResident": "Residents in Singapore", "NonResident": "Non-residents"}
CURRENCY = {"AllCurrencies": "All currencies", "SGD": "Singapore dollar"}


def tokens(text: str) -> list[str]:
    text = str(text or "").casefold().replace("&", " and ").replace("s$'000", " ").replace("s$ '000", " ")
    words = []
    for word in re.findall(r"[a-z0-9]+", text):
        for part in SYNONYMS.get(word, word).split():
            if len(part) > 3 and part.endswith("s") and not part.endswith("ss"):
                part = part[:-1]
            if part not in STOP:
                words.append(part)
    return words


def dimensions(row: dict) -> dict:
    """'Bk_Deposits=FixedDeposits; Bk_Residency=SingaporeResident' -> {'Bk_Deposits': 'FixedDeposits', ...}"""
    found = {}
    for pair in str(row.get("dimensions") or "").split(";"):
        if "=" in pair:
            key, value = pair.split("=", 1)
            found[key.strip()] = value.strip()
    return found


def describe(row: dict) -> dict:
    """The facts of one taxonomy row, in the shape every tool returns."""
    dims = dimensions(row)
    overview = next((o for o in overview_rows() if o["report"] == row["report"]), {})
    return {
        "cell_id": cell_id(row["report"], row["cell"]), "report": row["report"], "cell": row["cell"],
        "report_name": row.get("report_name") or "", "form": overview.get("appendix_annex") or row["report"],
        "frequency": next((overview[k] for k in SCOPES if overview.get(k) not in (None, "", "—")), None),
        "row_label": row.get("row_label") or "", "column_header": row.get("column_header") or "",
        "table": {"residency": RESIDENCY.get(dims.get("Bk_Residency"), dims.get("Bk_Residency")),
                  "currency": CURRENCY.get(dims.get("Bk_OtherCurrencies"), dims.get("Bk_OtherCurrencies"))},
        "xml_element": row.get("xml_element") or "", "xml_path": row.get("xml_path") or "",
        "in_xsd": row.get("in_xsd"), "data_type": row.get("data_type") or "",
        "dimensions": dims, "dimensions_readable": row.get("dimensions_readable") or "",
        "rule_ids": row.get("rule_ids") or "", "glossary_terms": row.get("glossary_terms") or "",
        "source": relative(TAXONOMY),
    }


def by_address(report: str, cell: str) -> dict | None:
    return taxonomy_index().get((report.upper(), cell.upper()))


def _forms(text: str) -> tuple[set[str] | None, str]:
    """Report codes a form description can mean. None when no form was given."""
    if not str(text or "").strip():
        return None, ""
    upper = str(text).upper().replace("-", " ")
    known = {r["report"] for r in overview_rows()} | {r["report"] for r in taxonomy_rows()}
    direct = [code for code in re.findall(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*\b", upper) if code in known and "_" in code]
    if direct:
        return set(direct), "report code"
    appendix = re.search(r"\b([A-M])\s?([0-9])\b", upper)
    annex = re.search(r"\bANNEX\s*([0-9]+)", upper)
    part = re.search(r"\bPART\s*([IVX]+|[0-9])\b", upper)
    part_code = ROMAN.get(part[1], part[1]) if part else None
    found = set()
    for row in overview_rows():
        appendices = {a.strip().upper() for a in str(row.get("appendix") or "").split(",")}
        annex_text = str(row.get("annex") or "").upper()
        row_annex = re.match(r"([0-9]+)", annex_text)
        row_part = re.search(r"PART\s*([IVX]+)", annex_text)
        code = f"{appendix[1]}{appendix[2]}" if appendix else ""
        if appendix and (code not in appendices or (not annex_text and row["report"].upper() != code)):
            continue
        if annex and (not row_annex or row_annex[1] != annex[1]):
            continue
        if part_code and (not row_part or row_part[1] != part_code):
            continue
        if appendix or annex or part_code:
            found.add(row["report"])
    if found:
        return found, "appendix, annex and part"
    words = set(tokens(text))
    named = {row["report"] for row in overview_rows() if words and words <= set(tokens(row.get("report_name") or ""))}
    return named, "report name"


def _best(labels: set[str], wanted: str, contained: bool = False) -> set[str]:
    """Labels that fit the words. Each label must hold every word; the fewest extra words wins (ties are kept).

    contained=True reads the other way round, for free text: the label's words must all appear in the text, and
    the most specific label wins.
    """
    query = set(tokens(wanted))
    if not query:
        return set(labels)
    scored = {}
    for label in labels:
        own = set(tokens(label))
        if not own:
            continue
        if contained:
            core = own - {"total"}
            if core and core <= query:
                scored[label] = -len(core)
        elif query <= own:
            scored[label] = len(own - query - {"total"})
    if not scored:
        return set()
    top = min(scored.values())
    return {label for label, score in scored.items() if score == top}


def _table(text: str) -> dict:
    """'Residents in Singapore, All currencies' -> {'Bk_Residency': 'SingaporeResident', 'Bk_OtherCurrencies': ...}"""
    t = re.sub(r"s\$\s*'?000", " ", str(text or "").casefold().replace("-", " "))
    wanted = {}
    if re.search(r"\bnon\s*residen", t):
        wanted["Bk_Residency"] = "NonResident"
    elif re.search(r"\bresiden", t):
        wanted["Bk_Residency"] = "SingaporeResident"
    if re.search(r"\ball\s+currenc", t):
        wanted["Bk_OtherCurrencies"] = "AllCurrencies"
    elif re.search(r"singapore\s+dollar|\bsgd\b|s\$|\blocal\s+currenc", t):
        wanted["Bk_OtherCurrencies"] = "SGD"
    return wanted


def _brief(row: dict) -> dict:
    d = describe(row)
    return {k: d[k] for k in ("cell_id", "report", "cell", "row_label", "column_header", "table", "xml_element")}


def _differs(rows: list[dict]) -> list[str]:
    """Which details would separate these candidates, in words."""
    need = []
    if len({r["report"] for r in rows}) > 1:
        need.append("form")
    if len({r.get("row_label") for r in rows}) > 1:
        need.append("row")
    if len({r.get("column_header") for r in rows}) > 1:
        need.append("column")
    if len({(dimensions(r).get("Bk_Residency"), dimensions(r).get("Bk_OtherCurrencies")) for r in rows}) > 1:
        need.append("table (residents or non-residents; all currencies or Singapore dollar)")
    return need


def find_cell(form: str = "", row: str = "", column: str = "", table: str = "", *, address: str = "",
              query: str = "") -> dict:
    """Resolve labels or an address to taxonomy cells.

    Returns {"status": "found" | "ambiguous" | "not_found", "cell": facts or None, "candidates": [...],
    "resolved": what each argument matched, "message": a sentence for the person}.
    """
    for text in (address, form, query):
        parts = split_cell_id(text) if text else None
        if parts and by_address(*parts):
            found = by_address(*parts)
            return {"status": "found", "cell": describe(found), "candidates": [], "resolved": {"address": cell_id(*parts)},
                    "message": f"Cell {cell_id(*parts)} found by its address."}
        if text is address and address:
            return {"status": "not_found", "cell": None, "candidates": [], "resolved": {"address": address},
                    "message": f"No cell {address} in the taxonomy. Use the form code and cell, e.g. B2_2_I J9."}

    free = bool(query) and not (row or column)
    reports, how = _forms(form or (query if free else ""))
    if form and not reports:
        return {"status": "not_found", "cell": None, "candidates": [], "resolved": {"form": form},
                "message": f"No form matches '{form}'. Try the appendix and annex, e.g. 'Appendix B2 Annex 2 Part I'."}
    pool = [r for r in taxonomy_rows() if (reports is None or r["report"] in reports) and r.get("dimensions")]
    resolved = {"form": sorted(reports) if reports else "any", "form_matched_by": how}

    rows_wanted, columns_wanted = (query, query) if free else (row, column)
    if rows_wanted:
        keep = _best({r["row_label"] for r in pool if r.get("row_label")}, rows_wanted, contained=free)
        pool = [r for r in pool if r.get("row_label") in keep]
        resolved["row"] = sorted(keep)
    if columns_wanted:
        keep = _best({r["column_header"] for r in pool if r.get("column_header")}, columns_wanted, contained=free)
        pool = [r for r in pool if r.get("column_header") in keep]
        resolved["column"] = sorted(keep)
    wanted_table = _table(table or (query if free else ""))
    if wanted_table:
        pool = [r for r in pool if all(dimensions(r).get(k) == v for k, v in wanted_table.items())]
        resolved["table"] = {k: (RESIDENCY | CURRENCY).get(v, v) for k, v in wanted_table.items()}

    if len(pool) == 1:
        cell = describe(pool[0])
        return {"status": "found", "cell": cell, "candidates": [], "resolved": resolved,
                "message": f"Resolved to {cell['cell_id']}: {cell['row_label']} × {cell['column_header']}, "
                           f"{cell['table']['residency']}, {cell['table']['currency']}."}
    if not pool:
        return {"status": "not_found", "cell": None, "candidates": [], "resolved": resolved,
                "message": "No cell matches all of form, row, column and table. Check the words against the form."}
    need = _differs(pool)
    candidates = [_brief(r) for r in sorted(pool, key=lambda r: (r["report"], r["cell"]))[:MAX_CANDIDATES]]
    return {"status": "ambiguous", "cell": None, "candidates": candidates, "resolved": resolved,
            "message": f"{len(pool)} cells fit. Name the " + (", ".join(need) or "cell address") + " to choose one.",
            "total_candidates": len(pool)}


__all__ = ["by_address", "describe", "dimensions", "find_cell", "tokens"]
