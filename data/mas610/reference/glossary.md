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
