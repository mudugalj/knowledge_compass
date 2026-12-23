"""MySQL connector using environment configuration and read-only capped reads."""

from pathlib import Path

from .database import records_for_tables
from .db_config import mysql_settings


class MySQLConnector:
    name = "mysql"

    def read_pages(self, path: Path) -> list[dict]:
        try:
            import pymysql
        except ImportError as exc:
            raise RuntimeError("MySQL support requires pymysql (pip install pymysql).") from exc
        settings = mysql_settings()
        settings["cursorclass"] = pymysql.cursors.Cursor
        connection = pymysql.connect(**settings)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SHOW TABLES")
                names = [row[0] for row in cursor.fetchall()]
            return records_for_tables(connection, names, "mysql", quote='`')
        finally:
            connection.close()

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        return []
