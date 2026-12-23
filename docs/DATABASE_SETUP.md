# Database setup

## Schema discovery

Selecting SQLite, DuckDB or MySQL as a source reads table and column names on demand. It does not expose business rows in arbitrary tables. For row-level evidence, import an approved CSV, Excel worksheet, JSON, XML or XSD file. Existing business views need a separate registration and permissions design.

## File-to-table import

On **Index**, select a folder, then choose one destination under **Data destination**. Use DuckDB or SQLite for a local file, or MySQL for a configured server. Click **Load data files** to process the checked data files. The app names each table using the filename and worksheet, with numeric suffixes for collisions. Every populated tab in a data workbook gets a separate table. **Table mapping** shows the names and row counts. CSV direct reading is a batch-wide option.

Successful imports remain available when another file fails. Correct the reported files and retry. The loader reuses unchanged imports at the same destination and preserves older versions when the source changes. Save or update the dataset once the selection is ready. File descriptions are editable in the grid. Automatic lookup can also use column names, worksheet names and file references in documents.

CSV and Excel use unique first-row headers. JSON and XML use parsed fields. See the [connector guide](CONNECTOR_GUIDE.md) for the available record formats and locators. Blank rows are skipped. CSV positions count logical records with the header at 1. Excel positions preserve worksheet row numbers. Formula cells use saved values. Keep the source file available. A changed file blocks use of the old import. Treat imported tables as immutable. The app checks IDs and record counts. It cannot detect every manual edit to an existing value.

The Python `load_table()` function accepts optional DuckDB decimal measures and lookup keys. The bulk UI uses the original text columns. Values used in calculations must be plain decimals with up to 28 integer and 10 fractional digits. Empty cells are omitted from numeric calculations. Row counts include all matches. Averages use decimal arithmetic and round half-even to ten fractional places. Confirm a consistent unit, period and currency before interpreting a total.

Use **Table lookups and calculations** for explicit columns and exact values. Automatic mode recognizes `How many rows match report=A1?`, `Average amount for report=A1` and `report=A1 cell=C4`. Use explicit filters for natural-language dates, multiple possible measures or complex scopes. Keys from multiple files link evidence. There are no inferred joins.

## Configuration in work/.env

| Setting | Purpose |
| --- | --- |
| `RAG_SQLITE_PATH`, `RAG_DUCKDB_PATH` | Optional default file destinations. Defaults are inside `.rag/data/` alongside the import catalog. |
| `RAG_MYSQL_HOST`, `RAG_MYSQL_PORT`, `RAG_MYSQL_DATABASE` | Target host, port (default 3306) and existing database. |
| `RAG_MYSQL_USER`, `RAG_MYSQL_PASSWORD` | Reader for schema discovery and approved imported tables. |
| `RAG_MYSQL_IMPORT_USER`, `RAG_MYSQL_IMPORT_PASSWORD` | Optional separate identity for imports. A read-only reader needs this separate account to publish a new table. |
| `RAG_MYSQL_SSL_MODE`, `RAG_MYSQL_CA_FILE` | Configure TLS consistently across connections. Use `verify_identity` with an approved CA file for verified hostnames. |

MySQL stages an import in a unique table and renames it after all batches succeed. Use a dedicated import database and an approved identity for table creation, inserts, rename and cleanup. SQLite and DuckDB imports use a transaction. If publication succeeds but writing local metadata fails, review the existing table and import catalog before retrying. Never commit credentials. The local app changes no grants.
