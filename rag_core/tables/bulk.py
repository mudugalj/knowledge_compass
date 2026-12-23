"""Load a selection into one database, retaining a source locator for every table."""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .storage import checksum, connect, default_table, load_table, previous_imports, remember


def table_bindings(binding):
    """An existing single-table import is also a valid one-item workbook."""
    return [binding, *binding.get("other_sheets", [])]


def expand_tables(sources):
    """Keep one file in the dataset, but route each worksheet independently."""
    tables = []
    for source in sources:
        binding = source.get("binding")
        if not binding or not binding.get("other_sheets"):
            tables.append(source)
            continue
        for item in table_bindings(binding):
            tables.append(dict(source, binding=item, workbook=source["label"],
                               label=f"{source['label']} · {item['sheet']}"))
    return tables


def sheet_names(path):
    """Skip blank tabs. A populated tab must have a header and at least one record."""
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        return [""]
    import openpyxl
    names = []
    with closing(openpyxl.load_workbook(path, read_only=True, data_only=True)) as workbook:
        for sheet in workbook.worksheets:
            if any(any(v is not None and v != "" for v in row) for row in sheet.iter_rows(values_only=True)):
                names.append(sheet.title)
    if not names:
        raise ValueError("The workbook has no populated worksheets.")
    return names


def _existing_tables(engine, target):
    """Reserve names already taken, including objects outside the app's catalog."""
    if engine != "mysql" and not Path(target).exists():
        return set()
    with connect(engine, target) as db, closing(db.cursor()) as cursor:
        cursor.execute("SELECT name FROM sqlite_master" if engine == "sqlite" else "SHOW TABLES")
        return {row[0].casefold() for row in cursor.fetchall()}


def _next_name(path, sheet, reserved):
    """Number collisions even when two long names normalize to the same identifier."""
    base = default_table(path, sheet) or "rag_data"
    name, i = base, 1
    while name.casefold() in reserved:
        i += 1
        suffix = f"_{i}"
        name = base[:63-len(suffix)] + suffix
    reserved.add(name.casefold())
    return name


def current(binding, engine, target, revision):
    """A saved worksheet-only import cannot stand in for an entire workbook."""
    return bool(binding and binding["engine"] == engine and binding["target"] == target
                and binding["digest"] == revision
                and (not binding["sheet"] or binding.get("whole_workbook"))
                and (engine == "mysql" or Path(target).is_file()))


@dataclass
class Outcome:
    source: dict
    status: str
    binding: dict | None = None
    error: str = ""


def _load_file(source, engine, target, reserved, progress):
    path = Path(source["path"])
    revision = checksum(path)
    previous = source.get("binding") or {}
    history = previous_imports(path)
    # A second run after a failed file, a changed selection or a switch back to a
    # previous destination can reuse the exact import without rewriting any rows.
    for saved in [previous, *history]:
        if current(saved, engine, target, revision) and all(
                b["table"].casefold() in reserved for b in table_bindings(saved)):
            return Outcome(source, "Reused", saved)
    partial = {x["sheet"]: x for x in history if x.get("partial_workbook")
               and x["engine"] == engine and x["target"] == target and x["digest"] == revision
               and x["table"].casefold() in reserved}
    sheets = sheet_names(path)
    loaded = []
    for sheet in sheets:
        entry = partial.get(sheet)
        if entry is None:
            name = _next_name(path, sheet, reserved)
            try:
                entry = load_table(path, engine, name, sheet=sheet, target=target,
                                   links=previous.get("links", ()), description=source.get("description", ""),
                                   unit=previous.get("unit", ""), period=previous.get("period", ""),
                                   progress=lambda n: progress(sheet, n))
            except ValueError as exc:
                raise ValueError(f"{sheet} · {exc}" if sheet else str(exc)) from exc
            if len(sheets) > 1:
                # Checkpoint successful tabs for retry. Do not publish a partial workbook.
                remember(dict(entry, partial_workbook=True), activate=False)
        loaded.append({k: v for k, v in entry.items() if k != "partial_workbook"})
    if any(entry["digest"] != revision for entry in loaded) or checksum(path) != revision:
        raise ValueError("Source changed during the load. Retry with the updated file.")
    binding = loaded[0]
    if binding["sheet"]:
        binding = dict(binding, whole_workbook=True, other_sheets=loaded[1:])
    remember(binding)
    return Outcome(source, "Loaded", binding)


def load_batch(sources, engine, target, progress=None):
    """Process one file at a time. A bad file does not roll back successfully loaded files."""
    target = str(target) if engine == "mysql" else str(Path(target).expanduser().resolve())
    if engine != "mysql" and Path(target).suffix.lower() not in {".sqlite", ".sqlite3", ".db", ".duckdb"}:
        raise ValueError("Use a database file ending in .sqlite, .sqlite3, .db or .duckdb.")
    reserved = _existing_tables(engine, target)
    for position, source in enumerate(sources):
        def notify(sheet="", rows=0):
            if progress:
                progress(position, source["label"], sheet, rows)

        notify()
        try:
            yield _load_file(source, engine, target, reserved, notify)
        except Exception as exc:
            if isinstance(exc, ValueError):
                message = str(exc)
            elif engine == "mysql":
                message = "Check the file format, MySQL connection and table creation permissions."
            else:
                message = f"Could not load this file ({type(exc).__name__}). Check its format and destination."
            yield Outcome(source, "Failed", error=message)
