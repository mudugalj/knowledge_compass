"""Bounded imports into new tables. Source records stay traceable by file and row."""

from contextlib import contextmanager, closing
import csv
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..connectors.database import quote_identifier
from ..connectors.db_config import DatabaseConfig, mysql_settings
from ..index_cache import digest, file_digest
from ..policy import require_source

ROOT = Path(__file__).resolve().parents[2] / ".rag" / "data"
ENGINES = {"duckdb": "DuckDB", "sqlite": "SQLite", "mysql": "MySQL"}


def catalog_dir():
    """Keep import references beside the selected dataset catalog."""
    return Path(os.environ["RAG_INDEX_DIR"]).expanduser().resolve() / "data" if os.getenv("RAG_INDEX_DIR") else ROOT


def checksum(path):
    require_source(path)
    info = path.stat()
    return file_digest(path, (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size))


def default_table(path, sheet=""):
    name = re.sub(r"[^a-z0-9]+", "_", f"{path.stem}_{sheet}".lower()).strip("_")
    return ("rag_" + name)[:63]


def table_name(name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,62}", name) or name.lower().startswith("sqlite_"):
        raise ValueError("Use 1–63 letters, digits or underscores. Start with a letter or underscore.")
    return name


def destination(engine):
    config = DatabaseConfig.from_env()
    if engine == "mysql":
        config.require_mysql()
        return f"{config.mysql_host}:{config.mysql_port}/{config.mysql_database}"
    if engine not in ENGINES:
        raise ValueError("Choose SQLite, DuckDB or MySQL.")
    configured = config.sqlite_path if engine == "sqlite" else config.duckdb_path
    return str((configured or catalog_dir() / f"tables.{engine}").resolve())


@contextmanager
def connect(engine, target, *, write=False):
    """Open the selected file or configured MySQL database. Never serialize credentials."""
    if engine == "mysql":
        import pymysql
        if target != destination("mysql"):
            raise ValueError("The MySQL destination has changed. Select a matching import.")
        db = pymysql.connect(**mysql_settings(write=write), autocommit=False)
    else:
        path = Path(target).expanduser().resolve()
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
        elif not path.is_file():
            raise ValueError("The imported database file is missing.")
        if engine == "sqlite":
            db = sqlite3.connect(path) if write else sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        elif engine == "duckdb":
            import duckdb
            db = duckdb.connect(str(path), read_only=not write)
        else:
            raise ValueError("Unknown database engine.")
    with closing(db):
        yield db


@contextmanager
def read_rows(path, sheet):
    """Stream the first row as headers, then preserve each original record number."""
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            yield csv.reader(stream, strict=True)
    elif path.suffix.lower() in {".xlsx", ".xlsm"}:
        import openpyxl
        with closing(openpyxl.load_workbook(path, read_only=True, data_only=True)) as book:
            if sheet not in book.sheetnames:
                raise ValueError("Choose an Excel worksheet.")
            yield book[sheet].iter_rows(values_only=True)
    else:
        from .structured import structured_rows
        if path.suffix.lower() not in {".json", ".jsonl", ".ndjson", ".xml", ".xsd"}:
            raise ValueError("Choose CSV, Excel, JSON, XML or XSD.")
        with closing(structured_rows(path)) as rows:
            yield rows


def create_table(cursor, engine, table, names):
    """Duplicate names fail at CREATE before any inserts can run."""
    mysql = engine == "mysql"
    quote = "`" if mysql else '"'
    name = quote_identifier(table_name(table), quote)
    fields = ", ".join(quote_identifier(n, quote) + (" LONGTEXT" if mysql else " TEXT") for n in names)
    cursor.execute(f"CREATE TABLE {name} (_rag_row BIGINT PRIMARY KEY, _rag_import CHAR(32), {fields})")


def write_rows(cursor, engine, table, names, data, import_id, progress=None):
    """Insert bounded batches into the table created by this import."""
    mysql = engine == "mysql"
    name = quote_identifier(table_name(table), "`" if mysql else '"')
    placeholders = ", ".join(["%s" if mysql else "?"] * (2 + len(names)))
    statement = f"INSERT INTO {name} VALUES ({placeholders})"

    def flush(batch):
        if engine == "duckdb":
            # A single columnar insert avoids a separate DuckDB call for each row.
            import pandas as pd
            frame = pd.DataFrame.from_records(batch, columns=["_rag_row", "_rag_import", *names])
            cursor.append(table, frame)
        else:
            cursor.executemany(statement, batch)

    count, batch = 0, []
    for number, row in enumerate(data, 2):
        if not row or all(v is None or v == "" for v in row):
            continue
        if len(row) != len(names):
            raise ValueError(f"Row {number} has {len(row)} fields. Expected {len(names)}.")
        batch.append((number, import_id, *(None if v is None else str(v) for v in row)))
        count += 1
        if len(batch) == (10000 if engine == "duckdb" else 1000):
            flush(batch)
            batch.clear()
            if progress:
                progress(count)
    if batch:
        flush(batch)
    if not count:
        raise ValueError("The source has headers but no data rows.")
    return count


def load_table(path, engine, table, *, sheet="", target=None, links=(), progress=None, metrics=(), keys=(), unit="", period="", description=""):
    """Only publish a new table after all rows are written and the source is checked."""
    path = Path(path).resolve()
    table = table_name(table)
    target = destination(engine) if target is None else str(target)
    if engine != "mysql":
        target = str(Path(target).expanduser().resolve())
        if Path(target) == path or Path(target).suffix.lower() not in {".db", ".sqlite", ".sqlite3", ".duckdb"}:
            raise ValueError("Choose a separate database file ending in .db, .sqlite, .sqlite3 or .duckdb.")
    before = checksum(path)
    token = uuid4().hex
    mysql = engine == "mysql"
    # MySQL DDL commits implicitly. Publish via a unique staging table and atomic rename.
    staging = f"rag_stage_{token}" if mysql else table
    with read_rows(path, sheet) as rows:
        names = [str(n).strip() if n is not None else "" for n in next(rows, ())]
        header_keys = {n.casefold() for n in names}
        if not names or any(not n or len(n) > 64 or "\x00" in n for n in names):
            raise ValueError("The first row must contain headers of 1–64 characters.")
        if len(header_keys) != len(names) or header_keys & {"_rag_import", "_rag_row"}:
            raise ValueError("Use unique column names. _rag_import and _rag_row are reserved.")
        if set(metrics).union(keys) - set(names):
            raise ValueError("Select only columns in the current data file.")
        if (metrics or keys) and engine != "duckdb":
            raise ValueError("Typed measures and lookup indexes require a DuckDB destination.")
        if any(key.startswith("_rag_") for key in {n.casefold() for n in names}):
            raise ValueError("Column names beginning with _rag_ are reserved.")
        numeric = {col: f"_rag_num_{i}" for i, col in enumerate(metrics)}
        with connect(engine, target, write=True) as db, closing(db.cursor()) as cursor:
            if not mysql:
                cursor.execute("BEGIN TRANSACTION")
            created = False
            try:
                create_table(cursor, engine, staging, names)
                created = True
                count = write_rows(cursor, engine, staging, names, rows, token, progress)
                if numeric or keys:
                    from .plans import decimal_query
                    name = quote_identifier(table)
                    for col, generated in numeric.items():
                        field = quote_identifier(col)
                        decimal_query(cursor, field, "min", col, f"FROM {name}", [])
                        cursor.execute(f"ALTER TABLE {name} ADD COLUMN {generated} DECIMAL(38,10)")
                        cursor.execute(f"UPDATE {name} SET {generated}=CAST(nullif(trim({field}), '') AS DECIMAL(38,10))")
                    if keys:
                        columns = ", ".join(map(quote_identifier, keys))
                        cursor.execute(f"CREATE INDEX rag_lookup_{token} ON {name} ({columns})")
                if checksum(path) != before:
                    raise ValueError("Source changed during import. Please try again.")
                if mysql:
                    cursor.execute(f"RENAME TABLE `{staging}` TO `{table}`")
                else:
                    cursor.execute("COMMIT")
            except BaseException:
                if mysql:
                    db.rollback()
                    if created:
                        cursor.execute(f"DROP TABLE IF EXISTS `{staging}`")
                else:
                    cursor.execute("ROLLBACK")
                raise
    return {"path": str(path), "engine": engine, "target": target, "table": table,
            "sheet": sheet, "headers": names, "rows": count, "digest": before,
            "import_id": token, "links": list(links), "numeric": numeric, "keys": list(keys),
            "unit": unit, "period": period, "description": description.strip(),
            "locator": {".json": "json_path", ".jsonl": "json_path", ".ndjson": "json_path",
                        ".xml": "xml_path", ".xsd": "xml_path"}.get(path.suffix.lower())}


def remember(binding, directory=None, *, activate=True):
    """One local JSON file per source. No duplicate row data and no credentials."""
    directory = directory or catalog_dir()
    directory.mkdir(parents=True, exist_ok=True)
    key = digest(binding["path"])
    target = directory / (key + ".json")
    history = directory / "imports" / key
    history.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=directory, delete=False, encoding="utf-8") as tmp:
        json.dump(binding, tmp)
    version = history / (digest(binding["import_id"]) + ".json")
    Path(tmp.name).replace(version)
    if not activate:
        return
    with NamedTemporaryFile(mode="w", dir=directory, delete=False, encoding="utf-8") as active:
        json.dump(binding, active)
    Path(active.name).replace(target)


def previous_imports(path, directory=None):
    directory = directory or catalog_dir()
    source = str(Path(path).resolve())
    folder = directory / "imports" / digest(source)
    entries = [json.loads(p.read_text()) for p in folder.glob("*.json")]
    return [entry for entry in entries if entry["path"] == source]


def recalled(path, directory=None):
    directory = directory or catalog_dir()
    source = str(Path(path).resolve())
    saved = directory / (digest(source) + ".json")
    if saved.exists():
        binding = json.loads(saved.read_text(encoding="utf-8"))
        if binding["path"] == source:
            return binding
    return None


def lookup_import(path, import_id=None):
    """A named dataset keeps its own table even when another import becomes active."""
    active = recalled(path)
    if not import_id or (active and active["import_id"] == import_id):
        return active
    return next((entry for entry in previous_imports(path) if entry["import_id"] == import_id), None)
