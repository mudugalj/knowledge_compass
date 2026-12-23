"""Spark pipeline job files (JSON) -> exact tables you can query, trace and narrate.

    parse.py    one job file  -> rows           (tolerant of key spelling drift, strips credentials)
    tables.py   a folder tree -> 7 tables       (jobs, sources, steps, columns, edges, tables, sequence) + CSV/Parquet
    cli         python -m rag_core.pipelines <folder> --out <folder>

A job file is a graph: sources -> derived steps (map, join, agg, sql, union) -> outputs. The tables keep every
expression, filter and join exactly as written. Meaning is added on top (narration, summaries), never instead of them.
"""
