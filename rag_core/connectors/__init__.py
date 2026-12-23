"""Source connectors, selected by name at runtime."""

from importlib import import_module

CONNECTORS = {
    "python_code": ("Python AST", ".python_code"),
    "java_code": ("Java AST", ".lineage"),
    "scala_code": ("Scala AST", ".lineage"),
    "powerpoint": ("PowerPoint slides", ".powerpoint"),
    "excel_data": ("Excel data", ".sql_table"),
    "json": ("JSON data", ".sql_table"),
    "pdf_text": ("PDF text", ".pdf_text"),
    "pdf_images": ("PDF text + retrieved page images", ".pdf_images"),
    "markdown": ("Markdown document", ".markdown"),
    "excel": ("Excel workbook (all sheets)", ".excel"),
    "csv_small": ("CSV (direct DuckDB queries)", ".csv_large"),
    "csv_large": ("CSV (direct DuckDB queries)", ".csv_large"),
    "sql_table": ("Saved data table", ".sql_table"),
    "xml": ("XML / XSD data", ".sql_table"),
    "sqlite": ("SQLite database (schema snapshot)", ".sqlite_db"),
    "duckdb": ("DuckDB database (schema snapshot)", ".duckdb_db"),
    "mysql": ("MySQL database (schema snapshot)", ".mysql_db"),
    "table_text": ("Table rows as searchable text", ".table_text"),
    "sql_big": ("Big data (text-to-SQL)", ".sql_big"),
}


FACTORIES = {
    "java_code": "JavaConnector", "scala_code": "ScalaConnector", "powerpoint": "PowerPointConnector",
    "json": "TableConnector", "excel_data": "TableConnector",
    "python_code": "PythonConnector",
    "pdf_text": "PDFConnector", "pdf_images": "PDFConnector", "excel": "ExcelConnector",
    "markdown": "MarkdownConnector", "csv_small": "CSVConnector", "csv_large": "CSVConnector",
    "sql_table": "TableConnector", "xml": "TableConnector", "sqlite": "SQLiteConnector",
    "duckdb": "DuckDBConnector", "mysql": "MySQLConnector", "table_text": "TextTableConnector", "sql_big": "BigDataConnector",
}


def get_connector(name: str):
    """Import just the requested connector implementation."""
    if name not in CONNECTORS:
        raise ValueError(f"Unknown connector {name!r}; choose {', '.join(CONNECTORS)}")
    module_name = CONNECTORS[name][1]
    module = import_module(module_name, package=__name__)
    return getattr(module, FACTORIES[name])()
