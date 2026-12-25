"""Prepare the MAS 610/1003 reference material once, so the app never parses it again.

The app reads PDF, Markdown, Excel, CSV and Parquet only. The raw MAS files (an XSD, a 60-tab form
template and two CSVs) are turned into those formats here, following the thumb rule:

  meaning  -> one small Excel workbook, narrated and searched by meaning
  lookups  -> Parquet files, queried with SQL (filter, count, list)

    python -m prep.mas610 [--raw data/mas610_raw] [--out data/mas610/reference]

Output (in --out):
  mas610_reference.xlsx    tabs: report_overview (one row per report), xsd_types (one row per data type,
                           with its allowed values)
  taxonomy.parquet         every report cell with its XML element, path, data type and dimensions
  template_formulas.parquet  every calculated cell of the form template: report, cell, label, formula
  xsd_enumerations.parquet one row per allowed value of each XSD type
  glossary.md              what the Parquet columns mean (the SQL writer reads it)
"""

import argparse
import re
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from rag_core.narrate import readable as unescape_spaces
from rag_core.tables.xml_export import schema_sheets, write_workbook

ROOT = Path(__file__).resolve().parent.parent
ALLOWED_VALUES_SHOWN = 40
OVERVIEW_COLUMNS = {"Foreign banks": "foreign_banks", "SG-inc: Consolidated": "sg_consolidated",
                    "SG-inc: Standalone": "sg_standalone", "SG-inc: Singapore operations": "sg_operations",
                    "SG-inc: Overseas subsidiaries": "sg_overseas_subsidiaries",
                    "SG-inc: Overseas branches": "sg_overseas_branches"}

GLOSSARY = """# MAS 610 / 1003 reference tables

Each table is a Parquet file in this folder. Use it for lookups, counts and lists.

## taxonomy
One row per cell of a regulatory report form.
- `report`: report code such as B1, B2_1, D3_1_I. `report_name`: its title.
- `cell`: the cell address on the form, for example C19. `section`, `row_label`, `column_header`: where the cell sits.
- `xml_element` and `xml_path`: the XML element that carries the cell's value, and its full path.
- `in_xsd`: whether that element exists in the XSD. `data_type`: its XSD data type (see xsd_enumerations).
- `dimensions` and `dimensions_readable`: the dimension keys that qualify the value, as codes and in words.
- `rule_ids`: validation rules that apply. `glossary_terms`: defined terms used by the cell.

## template_formulas
One row per calculated cell on the Excel form template.
- `report`: report code. `cell`: cell address. `label`: the row label next to it.
- `formula`: the Excel formula, for example `=SUM(C20:C27)`, which says how the cell is derived.

## report_overview
Which reports and annexes exist, who files them, how often and how big they are.
Use ONLY this table for questions about which reports or annexes exist, filing frequency, workload or form size.
- `report`, `report_name`, `group`, `appendix` (B3, D2, ...), `annex`, `appendix_annex`, `scope`.
- How often each kind of bank files it: `foreign_banks` (banks incorporated outside Singapore), and for
  Singapore-incorporated banks `sg_consolidated`, `sg_standalone`, `sg_operations`, `sg_overseas_subsidiaries`,
  `sg_overseas_branches`. Values: Monthly, Quarterly, Half-yearly, Annual, or '—' for not required.
- `data_points`, `xml_elements`, `validation_rules`: size of the form, as COUNTS only. To LIST which validation rules apply to a report, read the rule ids from `taxonomy.rule_ids` (example below).
- Each row is one FORM to file. One report code can have several forms (for example D2_I has one per currency in
  `scope`), some monthly and some quarterly. For workload count forms with `COUNT(*)`; for "how many report codes"
  use `COUNT(DISTINCT report)`.
- "Which reports / annexes are under an appendix, and what do they cover" means list `report`, `annex`,
  `report_name` and `scope` together. Never select `annex` on its own.
- To compare frequencies ("how many monthly and how many quarterly") GROUP BY the frequency column. Never filter
  to one of them.
- "Quarterly submission workload" means EVERYTHING filed during one quarter, monthly forms included. It is not the
  list of forms whose frequency is Quarterly. Use the workload example below with `foreign_banks <> '—'`.
- Every list of annexes must select the `report` code column (for example B2_2_I).
- Filing DEADLINES are not in any table. They are in the MAS Notice: for a deadline question reply NONE.

## xsd_enumerations
One row per allowed value of an XSD type.
- `type`: the type name. `value`: the allowed code. `label` and `documentation`: its meaning, where given.

## Business terms
- A report FAMILY such as "B2 reports", "all B1 reports" or "the D3 reports" means every report code that starts with that prefix, so B2 covers B2_1, B2_2_I, B2_2_II and so on. Match it with `report LIKE 'B2%'`, never `report = 'B2'`.
- "Cells" of a report are its rows in `taxonomy` (count them with COUNT(*)). "Data points" come from `report_overview.data_points`. Calculated cells and their logic are in `template_formulas`.
- "Loans and Advances" is written `LoansAdvances` or `Loans And Advances` inside `dimensions`. Match it with
  `regexp_matches(dimensions, '(?i)loans ?(and )?advances')`. Never search for "Loans" or "Advances" on their own.
- `dimensions` holds `key=value` pairs separated by `;`. The dimension is the part before `=`.

Example: which dimensions do Loans and Advances cells use, and which reports use them?
```sql
SELECT trim(split_part(d, '=', 1)) AS dimension, COUNT(*) AS cells,
       string_agg(DISTINCT report, ', ' ORDER BY report) AS reports
FROM (SELECT report, unnest(string_split(dimensions, ';')) AS d FROM taxonomy
      WHERE regexp_matches(dimensions, '(?i)loans ?(and )?advances')) AS matched
GROUP BY 1 ORDER BY cells DESC
```

## Questions people ask

Reports and annexes available (grouped, so the whole list fits):
```sql
SELECT appendix, COUNT(DISTINCT report) AS reports, string_agg(DISTINCT report, ', ' ORDER BY report) AS report_codes
FROM report_overview GROUP BY appendix ORDER BY appendix
```

Annexes and reports under one appendix:
```sql
SELECT report, annex, report_name, string_agg(DISTINCT foreign_banks, ', ') AS foreign_bank_frequency
FROM report_overview WHERE appendix = 'B2' GROUP BY report, annex, report_name ORDER BY report
```

Reports a bank files at one frequency. Use this shape for monthly, quarterly, half-yearly or annual:
```sql
SELECT DISTINCT report, report_name, appendix_annex FROM report_overview
WHERE foreign_banks = 'Half-yearly' ORDER BY report
```

Submission workload for foreign banks (use another frequency column for Singapore-incorporated banks). A quarter
has each monthly form 3 times and each quarterly form once. Half-yearly and annual forms fall due only in some
quarters, so leave their per-quarter figure empty:
```sql
SELECT foreign_banks AS frequency, COUNT(*) AS forms, COUNT(DISTINCT report) AS report_codes,
       SUM(data_points) AS data_points_each_time,
       CASE foreign_banks WHEN 'Monthly' THEN COUNT(*) * 3 WHEN 'Quarterly' THEN COUNT(*) END AS submissions_in_a_quarter,
       CASE foreign_banks WHEN 'Monthly' THEN SUM(data_points) * 3 WHEN 'Quarterly' THEN SUM(data_points) END AS data_points_in_a_quarter
FROM report_overview WHERE foreign_banks <> '—' GROUP BY foreign_banks ORDER BY forms DESC
```

Impact of changing a dimension (which reports, cells and XML elements use it):
```sql
SELECT report, COUNT(*) AS cells, COUNT(DISTINCT xml_element) AS xml_elements
FROM taxonomy WHERE regexp_matches(dimensions, 'Bk_Residency=') GROUP BY report ORDER BY report
```

Dimensions used by the cells of ONE report (no other filter unless the question names a business term):
```sql
SELECT trim(split_part(d, '=', 1)) AS dimension, COUNT(*) AS cells
FROM (SELECT unnest(string_split(dimensions, ';')) AS d FROM taxonomy WHERE report = 'B2_1') AS t
WHERE trim(d) <> '' GROUP BY 1 ORDER BY cells DESC
```

Validation rules that apply to a report: LIST the rule ids from `taxonomy.rule_ids` (comma separated).
`report_overview.validation_rules` is only their count.
```sql
SELECT string_agg(DISTINCT trim(r), ', ' ORDER BY trim(r)) AS rule_ids, COUNT(DISTINCT trim(r)) AS rules
FROM (SELECT unnest(string_split(rule_ids, ',')) AS r FROM taxonomy WHERE report = 'B1') AS t WHERE trim(r) <> ''
```

Impact of changing a cell (which calculated cells use it, directly or inside a SUM range):
```sql
SELECT report, cell, label, formula FROM template_formulas
WHERE report = 'B1' AND (regexp_matches(formula, '(^|[^A-Z])C19([^0-9]|$)') OR formula LIKE '%C8:C18%')
```

Example: which reports contain more than 20 cells? `SELECT report, COUNT(*) FROM taxonomy GROUP BY report HAVING COUNT(*) > 20`.
"""


def readable(name: str) -> str:
    """`Bk_Text_x0028_200_x0029_` -> `Bk_Text(200)`: undo XML's escaped characters."""
    return unescape_spaces(name).replace("_x0028_", "(").replace("_x0029_", ")")


def clean_report(sheet: str) -> str:
    """`B1_2(1)` -> `B1_2`."""
    return re.sub(r"\(\d+\)$", "", sheet.strip())


def type_rows(sheets: dict) -> pd.DataFrame:
    """One row per XSD type, with its facets and its allowed values in readable form."""
    values = pd.DataFrame(sheets["enumerations"])
    rows = []
    for item in sheets["types"]:
        mine = values[values["type"] == item["type"]] if len(values) else values
        shown = [f"{value} ({label})" if label else str(value)
                 for value, label in zip(mine["value"], mine["label"])]
        listing = ", ".join(shown[:ALLOWED_VALUES_SHOWN])
        if len(shown) > ALLOWED_VALUES_SHOWN:
            listing += f" … and {len(shown) - ALLOWED_VALUES_SHOWN} more (all in xsd_enumerations)"
        rows.append({"type": readable(item["type"]), "base_type": item["base"], "allowed_value_count": len(shown),
                     "allowed_values": listing,
                     "pattern": item["pattern"], "max_length": item["maxLength"], "min_length": item["minLength"],
                     "total_digits": item["totalDigits"], "fraction_digits": item["fractionDigits"]})
    return pd.DataFrame(rows)


def formula_rows(template: Path) -> pd.DataFrame:
    """Every formula cell of the template, with the nearest label to its left on the same row."""
    book = load_workbook(template)
    rows = []
    for sheet in book:
        for line in sheet.iter_rows():
            label = ""
            for cell in line:
                value = cell.value
                if isinstance(value, str) and value.startswith("="):
                    rows.append({"report": clean_report(sheet.title), "cell": cell.coordinate,
                                 "label": label, "formula": value})
                elif isinstance(value, str) and value.strip() and not label:
                    label = " ".join(value.split())
    return pd.DataFrame(rows, columns=["report", "cell", "label", "formula"])


def prepare(raw: Path, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    overview = pd.read_csv(raw / "report_overview.csv", dtype=str).fillna("")
    taxonomy = pd.read_csv(raw / "taxonomy.csv", dtype=str).fillna("")
    sheets = schema_sheets(next(raw.glob("*.xsd")))
    types = type_rows(sheets)
    formulas = formula_rows(next(raw.glob("*.xlsx")))
    enumerations = pd.DataFrame(sheets["enumerations"]).astype(str)

    write_workbook(out / "mas610_reference.xlsx", {
        "report_overview": overview.to_dict("records"),
        "xsd_types": types.astype(str).to_dict("records"),
    })
    overview.rename(columns=OVERVIEW_COLUMNS).astype({"data_points": int, "xml_elements": int, "validation_rules": int}) \
        .to_parquet(out / "report_overview.parquet", index=False)
    for name, frame in (("taxonomy", taxonomy), ("template_formulas", formulas), ("xsd_enumerations", enumerations)):
        frame.to_parquet(out / f"{name}.parquet", index=False)
    (out / "glossary.md").write_text(GLOSSARY, encoding="utf-8")
    return {"report_overview": len(overview), "xsd_types": len(types), "taxonomy": len(taxonomy),
            "template_formulas": len(formulas), "xsd_enumerations": len(enumerations)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--raw", type=Path, default=ROOT / "data" / "mas610_raw")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "mas610" / "reference")
    args = parser.parse_args()
    for name, count in prepare(args.raw, args.out).items():
        print(f"{name:20s} {count:>7,} rows")


if __name__ == "__main__":
    main()
