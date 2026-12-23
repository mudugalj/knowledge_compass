"""Resolve a local file to its saved database import for the terminal pipeline."""

from ..tables.storage import recalled


class TableConnector:
    name = "sql_table"

    @staticmethod
    def binding(path):
        entry = recalled(path)
        if not entry:
            raise ValueError("No saved import for this file. Load a new table in Manage indexes first.")
        return entry

    def read_pages(self, path):
        raise ValueError("Imported tables use live queries and skip embeddings.")


def get_connector():
    return TableConnector()
