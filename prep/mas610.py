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

## xsd_enumerations
One row per allowed value of an XSD type.
- `type`: the type name. `value`: the allowed code. `label` and `documentation`: its meaning, where given.

## Business terms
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
