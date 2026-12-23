"""Read-only DuckDB connector. Results are capped to avoid unbounded ingestion."""

from pathlib import Path

from .database import records_for_tables


class DuckDBConnector:
    name = "duckdb"

    def read_pages(self, path: Path) -> list[dict]:
        try:
            import duckdb
        except ImportError as exc:
            raise RuntimeError("DuckDB support requires duckdb (pip install duckdb).") from exc
        connection = duckdb.connect(str(path), read_only=True)
        try:
            names = [row[0] for row in connection.execute("SHOW TABLES").fetchall()]
            return records_for_tables(connection, names, "duckdb", quote='"')
        finally:
            connection.close()

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        return []
