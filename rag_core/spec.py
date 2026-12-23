"""Write a specification for one business term as Markdown.

Facts from the tables and the SQL lineage are written by code, so none are dropped or invented. A model writes only
the narrative, from numbered document passages it has to cite, and what it failed to cite is listed in the document.
"""

from __future__ import annotations

from datetime import date
import re

from .bigdata.store import connect
from .lineage.explain import explain
from .lineage.trace import LEVELS, narrow, summed, tables as lineage_tables, trace

SECTIONS = (  # heading, what to search for, what to write
    ("Purpose and definition", ("{t} definition", "what are {t}"),
     "what the term means and what it includes and excludes"),
    ("Reporting rules and classification", ("{t} classification instructions", "{t} breakdown by currency country counterparty"),
     "how amounts are to be classified, broken down and measured"),
    ("Submission deadlines", ("deadline to submit quarterly forms", "monthly and annual forms must be submitted within days"),
     "the submission deadline for each reporting frequency. Do not say which report or entity has which frequency"),
)
SYSTEM = ("You write one section of a regulatory reporting specification. Use only the numbered passages. Put the "
          "passage number in square brackets after every statement, for example [2]. If the passages do not say "
          "something, write 'Not stated in the passages.' Do not add a heading.")
PASSAGES, LOGIC_GROUPS, ITEMS = 6, 3, 12
PARTS = {"reports": "## Reports and cell counts", "dimensions": "## Key dimensions", "line_items": "## Line items",
         "rules": "## Validation rules", "formulas": "## Template formulas", "lineage": "## Calculation logic"}


def sections_of(options: dict) -> list[tuple[str, tuple[str, ...], str]]:
    """The narrative sections to write: the agent's own list, or the standard three."""
    mine = [(s["heading"], tuple(s["search"]) or ("{t} " + s["heading"],), s["write"])
            for s in options.get("sections", []) if s.get("heading") and s.get("write")]
    return mine or list(SECTIONS)


def parse_sections(text: str) -> list[dict]:
    """One section per line: heading | search; search | what to write. `{t}` stands for the term."""
    out = []
    for number, line in enumerate((x.strip() for x in text.splitlines()), 1):
        if not line:
            continue
        fields = [f.strip() for f in line.split("|")]
        if len(fields) != 3 or not fields[0] or not fields[2]:
            raise ValueError(f"Section line {number} needs: heading | searches | what to write.")
        out.append({"heading": fields[0], "search": [q.strip() for q in fields[1].split(";") if q.strip()],
                    "write": fields[2]})
    return out


def format_sections(options: dict) -> str:
    return "\n".join(f"{h} | {'; '.join(q)} | {w}" for h, q, w in sections_of(options))
FILLER = {"write", "create", "generate", "draft", "prepare", "produce", "give", "me", "us", "can", "you", "please",
          "a", "an", "the", "detailed", "full", "spec", "specs", "specification", "document", "design", "functional",
          "for", "of", "on", "about", "logic", "with", "and/or", "lineage", "reporting", "report", "sql", "including",
          "all", "in", "mas610", "show", "its", "markdown"}


def subject(question: str) -> str:
    """The business term asked about: the question without the words that only ask for a document."""
    text = re.split(r"(?i)\s+(?:logic\b|with\b|including\b)|[,.?;:]", question.strip())[0]
    words = text.split()
    while words and words[0].casefold() in FILLER:
        words.pop(0)
    while words and words[-1].casefold() in FILLER:
        words.pop()
    return " ".join(words)


def cell(value) -> str:
    return " ".join(str(value if value is not None else "").split()).replace("|", "\\|") or "-"


def table(head: list[str], rows: list) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
                      *("| " + " | ".join(cell(v) for v in row) + " |" for row in rows)])


def reference_data(collection) -> dict:
    """Find the reference tables by their columns and read the rows a specification draws on."""
    wanted = {"taxonomy": {"report", "cell", "row_label", "dimensions_readable"},
              "reports": {"report", "report_name", "appendix_annex", "foreign_banks"},
              "formulas": {"report", "cell", "label", "formula"}}
    data = {name: [] for name in wanted}
    for source in collection.big:
        if source.private:
            continue
        db = connect(source.tables)
        for item in source.tables:
            columns = [c[0] for c in db.execute(f'DESCRIBE "{item.name}"').fetchall()]
            for name, needed in wanted.items():
                if not data[name] and needed <= set(columns):
                    data[name] = [dict(zip(columns, row)) for row in db.execute(f'SELECT * FROM "{item.name}"').fetchall()]
    return data


SCOPES = ("Singapore specific", "Non-resident / outside Singapore", "By country or jurisdiction", "Not stated")
SCOPE_RULE = ("How country scope is read from each cell: *Singapore specific* means a Singapore resident, location or "
              "jurisdiction (the Singapore dollar is a currency and does not count); *non-resident* means a non-resident "
              "or outside-Singapore marker; *by country or jurisdiction* means the report, section or column is broken "
              "down by country, including named countries; anything else is *not stated*.")


def scope_of(row: dict) -> str:
    own = " ; ".join(str(row.get(k) or "") for k in ("dimensions_readable", "row_label", "column_header"))
    own = re.sub(r"(?i)singapore dollar|monetary authority of singapore", "", own)
    if re.search(r"(?i)non\s*-?\s*resident|outside singapore|not in singapore", own):
        return SCOPES[1]
    if re.search(r"(?i)singapore|\bSG\b", own):
        return SCOPES[0]
    wide = " ".join(str(row.get(k) or "") for k in ("report_name", "section", "column_header", "dimensions_readable"))
    return SCOPES[2] if re.search(r"(?i)countr|jurisdiction", wide) else SCOPES[3]


def dimensions_of(rows: list[dict]) -> list[list]:
    found: dict[str, tuple[set, set]] = {}
    for number, row in enumerate(rows):
        for part in re.split(r"[;\n]", str(row.get("dimensions_readable") or "")):
            name, sep, member = part.partition(":")
            if sep:
                cells, members = found.setdefault(name.strip(), (set(), set()))
                cells.add(number)
                members.add(" ".join(member.split()))
    return [[name, len(c), len(m), "; ".join(sorted(m)[:6]) + (" …" if len(m) > 6 else "")]
            for name, (c, m) in sorted(found.items(), key=lambda x: (-len(x[1][0]), x[0]))]


def coverage(term: str, data: dict, limit: int = ITEMS) -> tuple[list[str], list[str]]:
    """Sections written from the tables, and the gaps found while writing them."""
    low = term.casefold()
    rows = [r for r in data["taxonomy"] if any(low in str(r.get(k) or "").casefold() for k in
                                               ("section", "row_label", "column_header", "dimensions_readable"))]
    if not rows:
        return [], [f"No cell in the taxonomy mentions '{term}'."]
    by_report: dict[str, list[dict]] = {}
    for row in rows:
        by_report.setdefault(row["report"], []).append(row)
    info = {r["report"]: r for r in data["reports"]}
    order = sorted(by_report, key=lambda r: (-len(by_report[r]), r))
    counts = {r: [sum(scope_of(x) == s for x in by_report[r]) for s in SCOPES] for r in order}
    totals = [sum(c[i] for c in counts.values()) for i in range(len(SCOPES))]
    dimensions = dimensions_of(rows)
    out, gaps = [], []
    out.append("## Key facts\n\n" + "\n".join([
        f"- **{len(rows)} cells** in **{len(order)} reports** mention {term}.",
        "- Country scope: " + "; ".join(f"**{n}** {s.lower()}" for s, n in zip(SCOPES, totals)) + ".",
        "- Key dimensions: " + (", ".join(f"{d[0]} ({d[1]} cells)" for d in dimensions[:6]) or "none recorded") + ".",
        "- Largest reports: " + ", ".join(f"{r} ({len(by_report[r])})" for r in order[:5]) + "."]))
    out.append("## Reports and cell counts by country scope\n\n" + table(
        ["Report", "Name", "Appendix / annex", "Cells", *SCOPES, "Foreign banks", "SG-inc: Singapore operations"],
        [[r, info.get(r, {}).get("report_name") or by_report[r][0].get("report_name"),
          info.get(r, {}).get("appendix_annex"), len(by_report[r]), *counts[r], info.get(r, {}).get("foreign_banks"),
          info.get(r, {}).get("sg_operations")] for r in order]
        + [["**Total**", "", "", len(rows), *totals, "", ""]]) + "\n\n" + SCOPE_RULE)
    if unknown := [r for r in order if r not in info]:
        gaps.append("No frequency information for report(s) " + ", ".join(unknown) + ".")
    if dimensions:
        out.append("## Key dimensions\n\n" + table(["Dimension", "Cells", "Members", "Examples"], dimensions))

    items = ["## Line items by report"]
    for report in order:
        groups: dict[tuple, list[str]] = {}
        for row in by_report[report]:
            groups.setdefault((row.get("section"), row.get("row_label")), []).append(row["cell"])
        listed = list(groups.items())
        items.append(f"### {report}\n\n" + table(["Section", "Line item", "Cells"], [
            [s, label, ", ".join(c[:6]) + (f" and {len(c) - 6} more" if len(c) > 6 else "")]
            for (s, label), c in listed[:limit]]))
        if len(listed) > limit:
            items.append(f"{len(listed) - limit} more line items in {report} are not listed.")
            gaps.append(f"Line items of {report} are shortened to {limit} of {len(listed)}.")
    out.append("\n\n".join(items))

    rules = sorted({x.strip() for r in rows for x in str(r.get("rule_ids") or "").split(",") if x.strip()})
    if rules:
        out.append(f"## Validation rules\n\n{len(rules)} rule identifiers apply to these cells: {', '.join(rules)}.\n\n"
                   "The wording of each rule is in the validation rules file, not reproduced here.")
    mine = {(r["report"], r["cell"]) for r in rows}
    formulas = [f for f in data["formulas"] if (f["report"], f["cell"]) in mine]
    if formulas:
        out.append("## Template formulas\n\n" + table(["Report", "Cell", "Label", "Formula"], [
            [f["report"], f["cell"], f["label"], f"`{f['formula']}`"] for f in formulas[:40]]))
        if len(formulas) > 40:
            gaps.append(f"{len(formulas) - 40} further template formulas are not listed.")
    return out, gaps


def aliases(sql: str) -> dict[str, str]:
    """Which table each short name in the query stands for."""
    found = {}
    for name, short in re.findall(r"(?i)\b(?:from|join)\s+([A-Za-z_][\w.]*)(?:\s+(?:as\s+)?(?!(?:on|where|join|left|right|"
                                  r"inner|full|cross|group|order)\b)([A-Za-z_]\w*))?", sql):
        found[name.split(".")[-1]] = found[name] = name
        if short:
            found[short] = name
    # A WITH step is a name for a query, not a table: point it at the table that query reads.
    for step, base in re.findall(r"(?is)\b([A-Za-z_]\w*)\s+as\s*\(\s*select\b.*?\bfrom\s+([A-Za-z_][\w.]*)", sql):
        found = {short: base if name == step else name for short, name in found.items()}
    return found


def data_map(item: dict) -> list[list]:
    """Table and column behind each measure, filter and join of one level, from its parsed SQL."""
    a, short = item["analysis"], aliases(item["sql"])
    if not a["ok"]:
        return []
    base = sorted({v for v in short.values() if "." in v})

    def where(alias):
        if alias:
            return short.get(alias, alias)
        return base[0] if len(base) == 1 else "not qualified in the SQL"

    rows = []
    for text in a["outputs"]:
        if found := re.search(r"(?i)\b(sum|count|avg|min|max)\((.*)\)", text.rsplit(" AS ", 1)[0]):
            for alias, column in re.findall(r"(?:\b([A-Za-z_]\w*)\.)?\b([A-Za-z_]\w*)", found.group(2)):
                rows.append([item["level"], where(alias), column, f"measure: {found.group(1).lower()}"])
    for text in a["filters"]:
        if found := re.search(r"(?i)(?:\b([A-Za-z_]\w*)\.)?\b([A-Za-z_]\w*)\s*(=|!=|<>|>=|<=|>|<|\bin\b|\blike\b)\s*(.*)",
                              text.strip().removeprefix("(").removesuffix(")")):
            alias, column, operator, value = found.groups()
            words = {"=": "equals", "!=": "is not", "<>": "is not"}.get(operator, operator.lower())
            rows.append([item["level"], where(alias), column, f"filter: {words} {value}"])
        else:
            rows.append([item["level"], "-", "-", f"filter: {text}"])
    for text in a["joins"]:
        for alias, column in re.findall(r"\b([A-Za-z_]\w*)\.([A-Za-z_]\w*)", text.partition(" ON ")[2]):
            rows.append([item["level"], where(alias), column, "join key"])
    return rows


def shape(levels: list[dict]) -> str:
    """Two cells share their logic when the queries differ only in the values they filter on."""
    return "\n".join(f"{x['level']} {re.sub(chr(39) + '[^' + chr(39) + ']*' + chr(39), '?', ' '.join(x['sql'].split()))}"
                     for x in levels)


def logic(term: str, question: str, collection, options: dict, complete) -> tuple[list[str], list[str]]:
    data = lineage_tables(collection)
    synonyms = options.get("synonyms") or {}
    code = synonyms.get(term.casefold())
    cells = [c for c in data["lineage_cells"] if (code and c.get("product_family") == code)
             or term.casefold() in str(c.get("row_label") or "").casefold()]
    cells = narrow(question, cells, synonyms)[0] or cells  # e.g. only the currency named
    if not cells:
        return [], [f"No lineage cell matches '{term}', so the calculation logic from report to staging is missing."]
    traced = [trace(c["cell_id"], data, synonyms, options.get("levels") or LEVELS) for c in cells]
    groups: dict[str, list[dict]] = {}
    for result in (t for t in traced if t["kind"] == "trace" and t["levels"]):
        groups.setdefault(shape(result["levels"]), []).append(result)
    datasets = sorted({s.dataset for s in collection.big if s.private})
    out = ["## Calculation logic from lineage", f"Source: {', '.join(datasets)}. {len(cells)} cells match, "
           f"with {len(groups)} distinct query pattern(s).",
           table(["Cell", "Line item", "Currency", "Counterparty", "Residence"],
                 [[c.get(k) for k in ("cell_id", "row_label", "currency", "counterparty_filter", "residence_filter")]
                  for c in cells])]
    split: dict[tuple, list[str]] = {}
    for c in cells:
        split.setdefault((c.get("report"), c.get("country"), c.get("residence_filter")), []).append(c.get("currency"))
    out.append("### Lineage cells by country\n\n" + table(["Report", "Country code", "Residence rule", "Cells", "Currencies"], [
        [report, country, rule, len(v), ", ".join(sorted({str(x) for x in v}))]
        for (report, country, rule), v in split.items()]))
    gaps = []
    patterns = int(options.get("logic_patterns") or LOGIC_GROUPS)
    for number, members in enumerate(list(groups.values())[:patterns], 1):
        result = members[0]
        name = result["cell"]["cell_id"]
        out.append(f"### Logic pattern {number}: shown for {name}")
        out.append(f"Applies to {len(members)} cell(s): {', '.join(m['cell']['cell_id'] for m in members)}.")
        mapped = [row for x in reversed(result["levels"]) for row in data_map(x)]
        lowest = result["levels"][-1]["level"]
        measure = dict(summed([result["levels"][-1]])).get(lowest, "not identified")
        sources = sorted({t for level, t, _, use in mapped if level == lowest and use.startswith("measure")})
        conditions = [f"- `{table_}.{column}` {use.removeprefix('filter: ')}" for level, table_, column, use in mapped
                      if level == lowest and use.startswith("filter")]
        out.append(f"#### Business logic at {lowest} (source level)\n\n**Measure:** sum of `{measure}` from "
                   + (", ".join(f"`{t}`" for t in sources) or "an unidentified table")
                   + ("\n\n**Include only records where:**\n\n" + "\n".join(conditions) if conditions else ""))
        out.append("#### Data attributes and tables by level\n\n" + table(["Level", "Table", "Column", "Used as"], mapped))
        if complete:
            out.append("#### In words (model, check against the tables above)")
            out.append(explain(question, result, complete))
        out += [f"- {check}" for check in result["checks"]]
        out += [f"**{x['level']} SQL**\n\n```sql\n{x['sql']}\n```" for x in result["levels"]]
        gaps += [f"{name}: {check}" for check in result["checks"] if "not written in" in check]
    if len(groups) > patterns:
        gaps.append(f"{len(groups) - patterns} further query patterns are not shown in detail.")
    gaps.append("The queries were read, not run: equal results across levels are not verified.")
    return out, gaps


def write_spec(question: str, collection, options: dict, complete, progress=lambda text: None) -> dict:
    """Return {"term", "markdown", "steps"}. Raises ValueError when there is nothing to write about."""
    term = subject(question)
    if len(term) < 3:
        raise ValueError("Name what the specification is about, for example 'write the spec for loans and advances'.")
    collection.require_ready()
    steps, passages, narrative, gaps = [], [], [], []

    def done(text):
        steps.append(text)
        progress(text)

    include = set(options.get("include", PARTS))
    guidance = str(options.get("guidance") or "").strip()
    system = SYSTEM + (f"\nAlso follow this guidance from the owner:\n{guidance}" if guidance else "")
    for heading, queries, brief in sections_of(options):
        found = {}
        for query in queries:
            for row in collection.documents(query.replace("{t}", term), 8):
                if not row["source_file"].endswith("glossary.md"):
                    found.setdefault(row["location"], row)
        numbered = []
        for row in list(found.values())[:PASSAGES]:
            if row["location"] not in [p["location"] for p in passages]:
                passages.append(row)
            numbered.append((next(i for i, p in enumerate(passages, 1) if p["location"] == row["location"]), row))
        done(f"Searched the documents for '{heading.lower()}': {len(numbered)} passages")
        if not numbered:
            gaps.append(f"No passage found for '{heading}'.")
            continue
        text = complete("\n\n".join(f"[{i}] {r['text'][:1400]}" for i, r in numbered) +
                        f"\n\nWrite the section on {brief}. The specification is about '{term}'. Use short bullets.",
                        system).strip()
        allowed = {i for i, _ in numbered}
        lines = [x for x in text.splitlines() if len(x.strip()) > 30 and not x.lstrip().startswith(("#", "|"))]
        uncited = sum(not re.search(r"\[\d+\]", x) and "Not stated" not in x for x in lines)
        if wrong := sorted({int(n) for n in re.findall(r"\[(\d+)\]", text)} - allowed):
            gaps.append(f"'{heading}' cites passage numbers it was not given: {wrong}. Treat it with care.")
        if uncited:
            gaps.append(f"'{heading}' has {uncited} statement(s) without a citation. Verify them.")
        narrative.append(f"## {heading}\n\n{text}")
        done(f"Wrote '{heading}'")

    facts, more = coverage(term, reference_data(collection), int(options.get("line_items") or ITEMS))
    wanted = tuple(title for key, title in PARTS.items() if key in include)
    facts = facts[:1] + [part for part in facts[1:] if part.startswith(wanted)]
    gaps += more
    done("Read the report, line item, dimension and formula tables")
    sql, more = logic(term, question, collection, options, complete) if "lineage" in include else ([], [])
    gaps += more
    if "lineage" in include:
        done("Traced the matching lineage cells")
    if not passages and not facts and not sql:
        raise ValueError(f"Nothing about '{term}' was found in this workspace.")
    sources = ["## Sources cited", *(f"**[{i}]** {p['source_file']}, {p.get('local_location') or p['location']}\n\n> "
                                     + " ".join(p["text"].split())[:700] for i, p in enumerate(passages, 1))]
    head = (f"# Specification: {term[:1].upper() + term[1:]}\n\n"
            f"Draft generated on {date.today():%d %B %Y}. The narrative is written by a model and needs review; "
            "tables and SQL are copied from the sources.")
    parts = [head, *facts[:1], *narrative, *facts[1:], *sql,
             "## Gaps and points to verify\n\n" + "\n".join(f"- {g}" for g in gaps or ["None found automatically."]),
             "\n\n".join(sources)]
    return {"term": term, "markdown": "\n\n".join(parts) + "\n", "steps": steps}
