"""Shared helpers for read-only, bounded relational connector snapshots."""


def quote_identifier(name: str, quote: str = '"') -> str:
    return quote + name.replace(quote, quote + quote) + quote


def records_for_tables(connection, table_names, source_type: str, quote: str = '"') -> list[dict]:
    output = []
    ordinal = 0
    for table in table_names:
        qtable = quote_identifier(table, quote)
        cursor = connection.cursor()
        try:
            cursor.execute(f"SELECT * FROM {qtable} LIMIT 0")
            columns = [item[0] for item in cursor.description or ()]
        finally:
            cursor.close()
        ordinal += 1
        schema = f"Table {table}; columns: {', '.join(columns)}"
        output.append({"page": ordinal, "text": schema, "location": f"table={table};schema",
                       "source_type": source_type})
    return output
