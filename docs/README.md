# RAG design and user guide

This folder explains which component to select, when it fits, and what is
implemented or planned. The working scenario is a fictional MAS 610 reporting
bank with synthetic examples; the original biochemistry files are left untouched.

For a file-by-file developer map, see the [developer notes](DEVELOPER_NOTES.md).

## Read in this order

1. [Chunking guide](CHUNKING_GUIDE.md) — choose chunk boundaries and context handling.
2. [Connector guide](CONNECTOR_GUIDE.md) — choose a source connector and learn what it emits.
3. [Database setup](DATABASE_SETUP.md) — configure SQLite, DuckDB or MySQL without storing credentials in source.
4. [Dependency profiles](DEVELOPER_NOTES.md#dependency-profiles) — app, local inference, and optional connector packages.

## Current code status

- [Current sources and routing](CONNECTOR_GUIDE.md) covers documents, structured data imports and code lineage.
- Direct file and imported-table queries handle exact filters and aggregates. Standalone database connections show schemas. Static code matches require review.
- **Still in progress:** evaluate connector-specific citations and chunking on the MAS610 mock scenario, then record results before closing V20 in Excel.

Only enable connectors and optional libraries required for the current experiment.
