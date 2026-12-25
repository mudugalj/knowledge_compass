"""Turn the MAS 610 FAQ and Guidelines PDFs into Markdown with one section per question or guideline.

Both PDFs are tables. Read as pages and cut into fixed windows, a passage holds the end of one answer and the start
of the next and loses the appendix it belongs to. Here every question and every guideline becomes its own `###`
section under its appendix heading, with the PDF page in the heading, so a passage is one complete unit and a
citation still leads back to the page.

    python -m prep.mas610_docs [--pdfs data/mas610_raw/notices] [--out data/mas610/notices_announcements]

Every word of the source pages must reach the Markdown: the script stops if more than a handful are missing.
"""

import argparse
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAQ = "Frequently Asked Questions 3 Dec 2024.pdf"
GUIDELINES = "Guidelines for Notice 610 and 1003 dated 18 Aug 2020.pdf"
SECTION = re.compile(r"^\s*Appendix\s+[A-Z]\d*\b.*(\|\||Report\s*-|Annex)")  # Appendix I Part I || Report-…
LIST_ITEM = re.compile(r"^\s*(\(?[a-z]{1,3}\)|\(?\d{1,2}\)|[•▪●\-–]\s|\d{1,2}\.\s)")
MAX_MISSING = 0.002  # share of source words allowed to go missing (page furniture such as stray symbols)


def tidy(text: str) -> str:
    """Join wrapped lines into paragraphs; keep list items and blank-line breaks on their own lines."""
    out, para = [], []
    for raw in text.replace("\u00a0", " ").splitlines():
        line = " ".join(raw.split())
        if not line:
            if para:
                out.append(" ".join(para))
                para = []
            continue
        if LIST_ITEM.match(line) and para:
            out.append(" ".join(para))
            para = []
        para.append(line)
    if para:
        out.append(" ".join(para))
    return "\n\n".join(p for p in out if p)


def section_title(text: str) -> str:
    return " ".join(text.replace("||", " || ").split()).replace(" || ||", " ||")


# ---------------------------------------------------------------- FAQ: words placed by column position

def faq_items(doc):
    """Yield (section, number, page, question, response). Columns are fixed: S/N, Question, Response."""
    # Column edges come from each page's own table (a numbered row); a page whose table is not detected
    # keeps the edges of the page before.
    q_start, r_start = 107, 418
    section, item, after_section = "", None, False
    for page in doc:
        words = page.get_text("words")  # x0, y0, x1, y1, word, block, line, number
        tables = page.find_tables().tables
        if not words or not tables and page.number < 3:
            continue  # the contents pages
        for table in tables:
            for row, text in zip(table.rows, table.extract()):
                filled = [i for i, c in enumerate(text) if c and c.strip()]
                if len(filled) >= 3 and text[filled[0]].strip().isdigit() and row.cells[filled[1]]:
                    q_start, r_start = round(row.cells[filled[1]][0]), round(row.cells[filled[2]][0])
                    break
            else:
                continue
            break
        lines = {}
        for w in words:
            lines.setdefault((w[5], w[6]), []).append(w)
        flow = []  # (y, column, text) in reading order
        for key in sorted(lines, key=lambda k: (min(w[1] for w in lines[k]), min(w[0] for w in lines[k]))):
            ws = sorted(lines[key], key=lambda w: w[0])
            text = " ".join(w[4] for w in ws)
            y, x = min(w[1] for w in ws), ws[0][0]
            if (y < 60 or y > page.rect.height - 70) and x > q_start and re.fullmatch(r"\d{1,3}", text):
                continue  # page number, printed at the top and the bottom
            if text in ("S/N", "Question", "Response") or text == "S/N Question Response":
                continue
            if text == "Version Control":
                if item:
                    yield item
                return  # the last page: the document's version history, rendered on its own
            if SECTION.match(text) and x < q_start:
                flow.append((y, "section", text))
                continue
            column = "number" if x < q_start - 2 else "question" if x < r_start - 2 else "response"
            if column == "number" and not re.fullmatch(r"\d{1,3}", text):
                column = "question"  # a heading line that starts at the left margin
            flow.append((y, column, text))
        flow.sort(key=lambda f: f[0])
        for _, column, text in flow:
            if column == "section":
                if item:
                    yield item
                    item = None
                section, after_section = section_title(text), True
                continue
            if after_section and column == "question" and item is None:
                section = section_title(f"{section} {text}")  # a long heading wraps onto a second line
                continue
            after_section = False
            if column == "number":
                if item:
                    yield item
                item = {"section": section, "number": text, "page": page.number + 1, "question": [], "response": []}
                continue
            if item is None:
                item = {"section": section, "number": "", "page": page.number + 1, "question": [], "response": []}
            item[column].append(text)
    if item:
        yield item


def faq_markdown(doc) -> str:
    title = "Frequently Asked Questions on MAS Notices 610 and 1003 – Submission of Statistics and Returns"
    lines = ["---", f"title: {title}", f"source: {FAQ}", "issuer: Monetary Authority of Singapore",
             "published: 3 Dec 2024", "document_type: FAQ",
             f"note: Converted from {FAQ} by prep/mas610_docs.py, one section per question under its appendix. "
             "Page numbers are those of the PDF.", "---", ""]  # no body under a title: it would be retrieved
                                                                # as a passage that only repeats the name
    current, count = None, 0
    history = next((p for p in doc if "Version Control" in [l.strip() for l in p.get_text().splitlines()]), None)
    for item in faq_items(doc):
        # No heading per appendix: it would be a passage with no text. Each question names its appendix instead.
        current = item["section"] or "General"
        short = re.sub(r"\s*\|\|\s*Report\s*-.*$", "", current).replace(" || ", " ")
        label = f"Q{item['number']}" if item["number"] else "Note"
        question, response = tidy("\n".join(item["question"])), tidy("\n".join(item["response"]))
        lines += [f"### {short} · {label} (FAQ page {item['page']})", "",
                  f"**Appendix:** {current}", "",
                  f"**Question:** {question}" if question else "", "",
                  f"**Response:** {response}" if response else "", ""]
        count += 1
    if history is not None:
        lines += [f"## Version control (FAQ page {history.number + 1})", "",
                  "What changed in each version of this FAQ.", ""]
        for table in history.find_tables().tables:
            rows = [[tidy(c or "").replace("\n\n", "<br>") for c in r] for r in table.extract()]
            lines += markdown_table(rows, merge_header=False)
    return "\n".join(re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).splitlines()) + "\n", count


# ---------------------------------------------------------------- Guidelines: table cells, examples kept as tables

def page_events(page):
    """Tables and the text printed outside them, top to bottom: (y, "table", table) or (y, "text", text)."""
    import pymupdf
    tables = page.find_tables().tables
    boxes = [pymupdf.Rect(t.bbox) for t in tables]
    events = [(t.bbox[1], "table", t) for t in tables]
    for block in page.get_text("blocks"):
        rect = pymupdf.Rect(block[:4])
        text = block[4].strip()
        if text and not any(rect.tl + (rect.br - rect.tl) * 0.5 in box for box in boxes) \
                and not re.fullmatch(r"\d{1,3}", text):
            events.append((block[1], "text", text))
    return sorted(events, key=lambda e: e[0])


def clean(cell) -> str:
    return " ".join((cell or "").split())


def markdown_table(rows, merge_header=True) -> list[str]:
    """A Markdown table. A header printed over several lines arrives as several rows: rows that follow the first,
    start with an empty cell and hold no digits are folded into it."""
    rows = [[(c if "<br>" in (c or "") else clean(c)).replace("|", "/") for c in r] for r in rows]
    used = [i for i in range(max(map(len, rows))) if any(i < len(r) and r[i] for r in rows)]
    rows = [[r[i] if i < len(r) else "" for i in used] for r in rows if any(r)]
    head, body = rows[0], rows[1:]
    while merge_header and body and not body[0][0] and not any(re.search(r"\d", c) for c in body[0]):
        head = [f"{a} {b}".strip() for a, b in zip(head, body.pop(0))]
    body = body or [[""] * len(head)]
    return (["| " + " | ".join(c or " " for c in head) + " |", "|" + " --- |" * len(head)] +
            ["| " + " | ".join(c or " " for c in r) + " |" for r in body] + [""])


def ssic_sections(rows, page) -> list[str]:
    """One section per MAS industry class with its SSIC 2020 codes; "of which" rows become bullets.
    The columns shift from row to row, so cells are read in order, not by position."""
    out, current = [], None

    def flush():
        if current:
            out.extend([f"### SSIC mapping {current['number']}. {current['name']} (Guidelines page {page})", "",
                        f"**MAS 610/1003 industry classification:** {current['name']}", "",
                        f"**SSIC 2020 codes:** {current['codes']}", ""])
            out.extend(current["parts"] + ([""] if current["parts"] else []))
            if current["note"]:
                out.extend([f"**Clarifications:** {current['note']}", ""])

    for row in rows:
        cells = [clean(c) for c in row if clean(c)]
        if not cells or cells[0] in ("S/N", "610/1003"):
            continue
        if cells[0].isdigit():
            flush()
            current = {"number": cells[0], "name": cells[1] if len(cells) > 1 else "",
                       "codes": cells[2] if len(cells) > 2 else "", "note": " ".join(cells[3:]), "parts": []}
        elif current:
            name, codes, note = (cells + ["", ""])[:3]
            current["parts"].append(f"- {name}: SSIC {codes}" + (f". Clarification: {note}" if note else ""))
    flush()
    return out


def without_flattened_table(text, extras):
    """A guideline cell can also hold its example table as run-on text; the table is kept, the run-on copy cut."""
    rows = [value for kind, value in extras if kind == "row"]
    first = next((clean(c) for r in rows[:1] for c in r if clean(c)), "")
    at = text.find(first) if len(first) > 3 else -1
    return text[:at].rstrip() if at > 40 else text


def covered(text, table_text) -> bool:
    """True when every word of a text block already appears in the table just above it (a stray table row)."""
    words = set(tokens(text))
    return bool(words) and words <= set(tokens(table_text))


def guidelines_markdown(doc) -> str:
    """Guidelines 1–58 come as one numbered table (S/N, Category, Guideline, Application). After them, parts with a
    title at the top of the page: a worked example, the SSIC mapping and the credit facility illustrations."""
    title = "Guidelines for MAS Notice 610 and Notice 1003"
    lines = ["---", f"title: {title}", f"source: {GUIDELINES}", "issuer: Monetary Authority of Singapore",
             "published: 18 Aug 2020", "document_type: Guidelines",
             f"note: Converted from {GUIDELINES} by prep/mas610_docs.py, one section per guideline, then the worked "
             "example, the industry to SSIC mapping and the credit facility illustrations. Applies to names the "
             "reporting forms. Page numbers are those of the PDF.", "---", "", "## Guidelines", ""]
    item, count, annex, last_table = None, 0, False, ""

    def finish():
        nonlocal item, count
        if item:
            lines.extend([f"### Guideline {item['number']}. {clean(' '.join(item['category']))} "
                          f"(Guidelines page {item['page']})", "",
                          f"**Applies to:** {clean(' '.join(item['application']))}", "",
                          without_flattened_table(tidy("\n".join(item["guideline"])), item["extras"]), ""])
            rows = []
            for kind, value in item["extras"] + [("end", None)]:
                if kind != "row" and rows:
                    lines.extend(markdown_table(rows))
                    rows = []
                if kind == "row":
                    rows.append(value)
                elif kind == "text":
                    lines.extend([tidy(value), ""])
            count += 1
        item = None

    for page in doc:
        number = page.number + 1
        for y, kind, value in page_events(page):
            if kind == "text" and covered(value, last_table):
                continue
            if kind == "text":
                if y < 90 and count + bool(item) > 0:  # a title at the top of a page ends the guidelines
                    if not annex or not lines[-2].startswith("## "):
                        finish()
                        annex = True
                        first, *rest = value.splitlines()
                        lines.extend([f"## {clean(first)} (Guidelines page {number})", ""])
                        lines.extend([tidy("\n".join(rest)), ""] if any(r.strip() for r in rest) else [])
                    else:
                        lines.extend([f"**{clean(value)}**", ""])  # a subtitle under the part's title
                elif annex:
                    lines.extend([tidy(value), ""])
                elif item:
                    item["extras"].append(("text", value))
                continue
            rows = value.extract()
            last_table = " ".join(clean(c) for r in rows for c in r)
            head = [clean(c) for c in rows[0] if clean(c)]
            if annex:
                if head[:2] == ["S/N", "Industry Classification in MAS"]:
                    lines.extend(ssic_sections(rows, number))
                elif len(head) == 1 and head[0].startswith("Illustration"):
                    lines.extend([f"### {head[0]} (Guidelines page {number})", ""] + markdown_table(rows[1:]))
                else:
                    lines.extend(markdown_table(rows))
                continue
            numbered = [r for r in rows if r and clean(r[0]).isdigit()]
            roles = {}
            if numbered:
                filled = [i for i, c in enumerate(numbered[0]) if clean(c)]
                roles = {filled[0]: "number", filled[1]: "category", filled[2]: "guideline", filled[-1]: "application"}
            for row in rows:
                cells = [(i, clean(c)) for i, c in enumerate(row) if clean(c)]
                if not cells or [t for _, t in cells][:2] == ["S/N", "Category"]:
                    continue
                if roles.get(cells[0][0]) == "number" and cells[0][1].isdigit():
                    finish()
                    item = {"number": cells[0][1], "page": number, "category": [], "guideline": [],
                            "application": [], "extras": []}
                    for i, text in cells[1:]:
                        item[roles.get(i, "guideline")].append((row[i] or "").strip())
                elif item and roles and all(i in roles and roles[i] != "number" for i, _ in cells):
                    for i, _ in cells:  # the row carries on across a page break
                        item[roles[i]].append((row[i] or "").strip())
                elif item:  # a worked example drawn as a table inside the guideline
                    item["extras"].append(("row", list(row)))
    finish()
    return "\n".join(fold_empty_headings(re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).splitlines())) + "\n", count


def fold_empty_headings(lines: list[str]) -> list[str]:
    """A heading with nothing under it would be retrieved as a passage that holds only its title. Drop it and
    name it under the next heading instead ("Part of: …")."""
    out, pending, dropped = [], [], False
    for i, line in enumerate(lines):
        if dropped and not line.strip():
            continue  # the blank line under a dropped heading
        dropped = False
        if line.startswith("#"):
            nxt = next((l for l in lines[i + 1:] if l.strip()), "")
            if nxt.startswith("#") and len(nxt.split()[0]) > len(line.split()[0]):
                pending.append(re.sub(r"\s*\(Guidelines page \d+\)$", "", line.lstrip("# ").strip()))
                dropped = True
                continue
            out.append(line)
            if pending:
                out += ["", "Part of: " + " · ".join(pending)]
                pending = []
        else:
            out.append(line)
    return out


# ---------------------------------------------------------------- checks and entry point

def tokens(text: str) -> Counter:
    return Counter(re.findall(r"[a-z]+|[0-9]+", text.casefold()))


def coverage(doc, markdown: str, skip_pages: int) -> tuple[float, list[str]]:
    """Share of the source words (after the contents pages) missing from the Markdown, and some examples."""
    furniture = {"S/N", "Question", "Response", "S/N Category", "Category", "Guideline", "Application"}
    source = Counter()
    for page in doc:
        if page.number < skip_pages:
            continue
        lines = [line.strip() for line in page.get_text().splitlines() if line.strip()]
        if lines and re.fullmatch(r"\d{1,3}", lines[0]):
            lines = lines[1:]  # the page number at the top
        footer = [w[4] for w in page.get_text("words")
                  if w[1] > page.rect.height - 70 and w[0] > 400 and re.fullmatch(r"\d{1,3}", w[4])]
        source += tokens("\n".join(line for line in lines if line not in furniture))
        source -= tokens(" ".join(footer))  # and at the bottom
    missing = source - tokens(markdown)
    lost = sum(missing.values())
    return lost / max(sum(source.values()), 1), [w for w, _ in missing.most_common(15)]


def convert(pdfs: Path, out: Path) -> dict:
    import pymupdf
    out.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, build, target, skip in [(FAQ, faq_markdown, "FAQ_MAS610_1003_3_Dec_2024.md", 3),
                                      (GUIDELINES, guidelines_markdown, "Guidelines_MAS610_1003_18_Aug_2020.md", 0)]:
        with pymupdf.open(pdfs / name) as doc:
            markdown, count = build(doc)
            missing, examples = coverage(doc, markdown, skip)
        if missing > MAX_MISSING:
            raise ValueError(f"{name}: {missing:.2%} of the words did not reach the Markdown, for example {examples}.")
        (out / target).write_text(markdown, encoding="utf-8")
        report[target] = (count, missing, examples)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--pdfs", type=Path, default=ROOT / "data" / "mas610_raw" / "notices")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "mas610" / "notices_announcements")
    args = parser.parse_args()
    for target, (count, missing, examples) in convert(args.pdfs, args.out).items():
        print(f"{target:45s} {count:4d} sections · {missing:.2%} of source words not found {examples[:5]}")


if __name__ == "__main__":
    main()
