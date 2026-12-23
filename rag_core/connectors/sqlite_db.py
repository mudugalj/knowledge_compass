"""Read-only SQLite connector for small/local reference databases."""

from pathlib import Path
import sqlite3

from .database import records_for_tables


class SQLiteConnector:
    name = "sqlite"

    def read_pages(self, path: Path) -> list[dict]:
        uri = f"file:{path.resolve()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        try:
            names = [row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )]
            return records_for_tables(connection, names, "sqlite")
        finally:
            connection.close()

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        return []
