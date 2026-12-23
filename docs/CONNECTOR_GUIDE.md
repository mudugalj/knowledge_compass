# Choosing a source in V20.9

Start in **Index**. Select a file or folder, give the dataset a name and review **Include**, **Size**, **Handling** and **Description**. Sizes use decimal units. A description is optional. Add business terms that people actually use, such as “retail deposits, current account balances”. Keep credentials out of descriptions.

| Source | How it runs | What a citation points to |
| --- | --- | --- |
| PDF text | Searchable text is chunked and embedded. | PDF page and matching passage |
| PDF with images | Retrieve using text and send up to three matching page images to a compatible model if enabled. Scanned pages need OCR first. | PDF page, optional page image |
| Markdown | Split around headings or choose another method. Simple front matter fields support filtering. | Document or section start line |
| PowerPoint | Index slide text in presentation order. PPTX and PPTM preserve slide numbers. Legacy PPT text support is limited to readable slide lists. Convert older files to PPTX if needed. | Slide number |
| Small Excel | Index text from all worksheets or enable **Load small Excel workbooks as data** for exact queries. | Sheet and available row span |
| Large Excel | Load each populated tab into its own table. Include the worksheet name in a question when column names overlap. | Worksheet row or calculation |
| CSV of any size | Load all included CSV files together or enable **Keep CSV files in place** to query them directly with DuckDB. | Logical CSV record or calculation |
| JSON, JSONL, NDJSON | Import objects, arrays or line-delimited records. Nested objects use dotted names. A single array property can supply records. Lists inside a record stay in one cell. | Parsed record and JSON location |
| XML | Flat repeated record elements can become rows. Structured nodes retain paths, namespaces, text and attributes. Inspect the columns before calculating. | Parsed record and XML path |
| XSD | Import the schema inventory including element names, attributes and parent paths. Counting schema nodes differs from counting transactions. Schema validation is a separate task. | Schema record and path |
| Python, Java, Scala | Select the language explicitly. Python uses the standard AST, Java and Scala use Tree-sitter. Search symbol names, source text and direct calls across selected files. | Qualified symbol and source lines |
| SQLite, DuckDB, MySQL connections | Read schema names and columns. Import a file for row queries. | Table schema |

The default Excel threshold is **1,000,000 bytes or 10,000 rows across worksheets**, including headers. Change `RAG_EXCEL_DATA_BYTES` and `RAG_EXCEL_DATA_ROWS` before starting the app to tune it. Worksheet dimensions can include formatted blank rows. The app supports XLSX and XLSM. Convert XLS first.

## Load a batch

1. Choose **Browse folder** and review the detected formats. Use **Include** to skip files. Add optional business terms in **Description**.
2. Under **Data destination**, choose **DuckDB**, **SQLite** or **MySQL** once. MySQL uses the credentials configured in [the database guide](DATABASE_SETUP.md).
3. Click **Load data files** once. Each populated Excel tab gets a table. **Table mapping** lists assigned names and row counts. If two names collide, the new table gets a numbered suffix. A failed file can be retried without rewriting successful tables.
4. Use **Save dataset** or **Update dataset** to keep the file selection, descriptions and table references. A document indexing run also saves the selection. **Chroma** and **In memory** appear only for document indexing.
5. If parsing fails, check the reported file, fix its format and headers, re-upload it or replace the local copy, and refresh the status. Uncheck it to proceed with the other files. Re-import changed data under a new table name.

## Try the MAS dataset

### Compare the product families

Select **MAS610 · Product families**. This prepared dataset joins the 18 names in `lineage/model/report_to_sat.json` with explicit PRODUCT roots in `outputs/taxonomy/catalog/cells.jsonl`. A descendant separated by `›` belongs to its parent. Composite labels without an explicit root remain outside that family. This measures the sample product taxonomy. It does not apply draft bank decision rules or infer which combinations are legally required.

Under **Structured**, ask `Show the count of reporting dimensions for each product family`. Compare the two counts. All keys includes PRODUCT once. Other keys excludes it. Open **Inspect a product family** to view a supporting cell, catalogue line, field path and sample XML path presence for each dimension. A sample XML path alone cannot establish that a cell was reported.

Under **Document Q&A**, try `Explain Loans and Advances and the sector breakdown`. The Markdown connector uses headings to keep a family's examples together. When the question asks for a count, the app reads all matched cells before calculating totals. It cannot calculate coverage from the first few matched passages.

### Inspect the original files

Under **Ask**, select the dataset, choose **Structured** and try these questions one at a time.

- `How many rows in taxonomy?` matches the file name.
- `report=A1 cell=C4` requires both columns.
- `How many rows in XML schema element=element?` counts element declarations in the imported schema.
- `How many reporting dimensions are used for Loans and Advances?` counts distinct named types with an exact enumeration key or label and a direct field reference. The December 2021 schema has six such types and 20 references in 13 sections. This operation uses all matches before the preview limit.
- `Which reporting dimensions use "Loans and Advances"?` shows member records, the sections using each type and other enumerated fields in the same groups. The XSD lookup follows direct local type references in a single schema of up to 250,000 imported nodes. It does not resolve external schemas or determine which combinations a regulator requires. Search the reporting instructions for those rules.
- `How many rows for report=A1?` needs an explicit choice when several tables have that field.

**Automatic** uses explicit filenames or table names, meaningful filename words, descriptions, columns, Markdown references and manually linked documents. Descriptions guide source selection. Supply exact values such as `report=A1` for filters. The available calculations are count, sum, average, minimum and maximum. Use **Table lookups and calculations → Choose a file** to specify columns and filters when wording is ambiguous.

Check the proposed file, operation, filters, selected evidence and match reason before generating the answer. Row previews are limited. Aggregates use all matching rows. There are no automatic joins. For the AST search, a matching call name is a candidate dependency. Verify overloads, aliases and dynamic dispatch against the source.
