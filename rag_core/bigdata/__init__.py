"""Big or transactional data: load into DuckDB and answer with text-to-SQL.

Thumb rule used across the project:
    data that carries meaning        -> narrate it, chunk it, embed it     (rag_core/narrate.py)
    data you filter, join or total   -> keep it as a table, ask it in SQL  (this package)

    routing.py   decide which path a file takes
    store.py     turn a file into DuckDB-readable tables, plus its glossary
    text2sql.py  write, check and run one read-only query
"""
