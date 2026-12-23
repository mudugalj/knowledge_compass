# MAS 610 / 1003 reference tables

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
