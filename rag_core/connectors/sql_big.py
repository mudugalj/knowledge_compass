"""Placeholder so the registry knows `sql_big`. These files are never chunked: see rag_core/bigdata."""


class BigDataConnector:
    name = "sql_big"

    def read_pages(self, path):
        raise ValueError("Big data files are queried with text-to-SQL, not indexed. See rag_core/bigdata.")
