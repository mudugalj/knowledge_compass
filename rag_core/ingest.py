"""From a folder of files to a dataset that is ready for questions, in steps the Sources page can run one at a time.

    scan(folder)            find the files and decide, for each, how it will be used (no heavy work)
    load(scan, labels)      put tables and large data files into DuckDB          (the "Load" button)
    embed(scan, labels)     chunk and embed the files that are searched by meaning (the "Embed" button)
    ingest(folder)          all three with the defaults: the simple path used by the CLI and tests

The thumb rule decides each file's route: meaning is narrated, chunked and embedded; filtering and totals go
to a table or to DuckDB and text-to-SQL. Nothing here imports a UI.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .bigdata.routing import SQL, count_rows, route
from .bigdata.store import glossary_for, prepare
from .collection import RAGCollection, discover_sources
from .connectors.capabilities import DATA, NATIVE
from .connectors.table_text import MAX_ROWS as MAX_TABLE_TEXT_ROWS
from .datasets import Dataset, index_dir, saved_datasets
from .local_models import configured
from .pipelines.build import GLOSSARY, build as build_pipelines
from .plan import PlanRow, chunk_technique, describe
from .tables.bulk import load_batch
from .tables.storage import destination

Progress = Callable[[str, float], None]  # message, fraction 0..1
FileStep = Callable[[PlanRow], None]  # one row changed: progress, passages or status
DEFAULT_STRATEGY = "fixed+metadata"
TEXT_SUFFIX = " (rows)"
TEXT_TABLE_SUFFIXES = {".csv", ".xlsx", ".xlsm"}  # data files that can also be narrated as text
MAX_NARRATED_ROWS = MAX_TABLE_TEXT_ROWS


@dataclass
class FileReport:
    label: str
    status: str  # "ready", "text only" or "skipped"
    detail: str = ""


@dataclass
class IngestReport:
    dataset: str
    files: list[FileReport] = field(default_factory=list)
    chunks: int = 0

    @property
    def problems(self) -> list[FileReport]:
        return [f for f in self.files if f.status != "ready"]


@dataclass
class Unit:
    """One row of the plan: a file (or a text copy of one) that is loaded into a database or chunked and embedded."""

    row: PlanRow
    member: dict  # saved in the dataset once the unit is done
    kind: str  # "db", "table" or "chunk"
    done: bool = False
    reported: bool = True  # False for the members built from pipeline JSON, which have their own notes
    error: str = ""
    proposal: dict | None = None  # document tags found by `proposed_metadata`
    rows: int | None = None  # row count of a data file, read when first needed
    order: int = 0  # position in the folder listing, so a hidden row comes back in its place


@dataclass
class Scan:
    name: str
    root: str
    units: dict[str, Unit] = field(default_factory=dict)
    notes: list[FileReport] = field(default_factory=list)
    backend: str = "memory"
    hidden: dict[str, Unit] = field(default_factory=dict)  # rows the user chose not to use for a table (see set_plan)

    @property
    def rows(self) -> list[PlanRow]:
        return [unit.row for unit in self.units.values()]

    def pick(self, kinds: set[str], labels) -> list[Unit]:
        return [u for label, u in self.units.items() if u.kind in kinds and (labels is None or label in labels)]


def choose_sources(folder: str) -> tuple[list[dict], list[FileReport]]:
    """Pick sensible defaults: PDFs as text, Excel as data, no code files or databases."""
    found, notes = discover_sources(folder, pdf_connector="pdf_text")
    skipped = [FileReport(note, "skipped") for note in notes]
    sources = []
    for source in found:
        if source["connector"] in NATIVE or source["connector"] == "mysql":
            skipped.append(FileReport(source["label"], "skipped", "Code and databases are opt-in on the Index page."))
        else:
            sources.append(dict(source, connector="excel_data") if source["connector"] == "excel" else source)
    return sources, skipped


def to_big(source: dict, out: Path) -> dict:
    """Swap a file for a text-to-SQL member: its tables are converted once and read by DuckDB."""
    path = Path(source["path"])
    tables = prepare(path, out / source["label"].replace("/", "__"))
    return dict(source, connector="sql_big", format="Big data", tables=[asdict(t) for t in tables],
                glossary=glossary_for(path))


def pipeline_members(root: Path, name: str) -> tuple[list[dict], set[str], list[FileReport]]:
    """Spark pipeline job files: SQL tables for exact questions plus one narrated Markdown per job.

    Returns (members, paths of the job files it replaces, per-file reports)."""
    built = build_pipelines(root, index_dir() / "pipelines" / name)
    if not built.jobs:
        return [], set(), []
    tables = [{"name": f"pipeline_{table}", "file": path, "source": str(root)} for table, path in built.tables.items()]
    members = [{"path": built.tables["jobs"], "label": "Pipeline tables (jobs, steps, columns, edges)", "format": "Big data",
                "connector": "sql_big", "tables": tables, "glossary": GLOSSARY}]
    members += [{"path": str(doc), "label": f"{doc.parent.name}/{doc.name}", "format": "Markdown", "connector": "markdown"}
                for doc in built.documents]
    reports = [FileReport(f"{len(built.jobs)} pipeline jobs", "ready",
                          f"{built.n_steps:,} steps, {built.n_columns:,} columns: exact questions use SQL, meaning questions use the narrated jobs")]
    reports += [FileReport(problem.split(":")[0], "ready", "note: " + problem.split(": ", 1)[-1]) for problem in built.problems]
    return members, {str(p) for p in built.jobs}, reports


def load_tables(sources: list[dict], engine: str = "duckdb") -> dict[str, str]:
    """Import every data file. Returns {label: error} for files that could not be loaded."""
    failures = {}
    data = [s for s in sources if s["connector"] in DATA]
    for outcome in load_batch(data, engine, destination(engine)):
        if outcome.binding:
            outcome.source["binding"] = outcome.binding
        else:
            failures[outcome.source["label"]] = outcome.error
    return failures


def classify(source: dict) -> str:
    """"db" for every data file (counts, filters and joins across files are answered with SQL, not guessed),
    "chunk" for everything read as text. "table" is only a fallback for a file DuckDB could not read."""
    if source["connector"] == "sql_big" or source["connector"] in DATA:
        return "db"
    return "chunk"


def wants_twin(source: dict) -> bool:
    """A data file that is not too big also gets a narrated copy, so open questions can cite its rows."""
    if source["connector"] not in DATA:
        return False
    try:
        return route(Path(source["path"])) != SQL
    except (OSError, ValueError):
        return True


def twin_of(source: dict) -> dict:
    """The searchable text copy of a data file, so open questions can cite its rows."""
    return dict(source, connector="table_text", format="Table rows", label=source["label"] + TEXT_SUFFIX)


def add(scan: Scan, member: dict, kind: str, strategy: str, *, done=False, reported=True) -> None:
    row = describe(member, strategy, kind)
    if done:
        row.progress, row.status = 1.0, "loaded"
    scan.units[row.label] = Unit(row, member, kind, done, reported, order=len(scan.units) + len(scan.hidden))


def scan(folder: str, name: str | None = None, strategy: str = DEFAULT_STRATEGY, backend: str = "memory") -> Scan:
    """Find the files and plan what each will become. Reads row counts, loads and embeds nothing."""
    root = Path(folder).expanduser().resolve()
    name = name or root.name
    sources, skipped = choose_sources(str(root))
    extra, replaced, notes = pipeline_members(root, name)
    sources = [s for s in sources if s["path"] not in replaced]
    if not sources and not extra:
        raise ValueError("No supported files were found in that folder.")
    result = Scan(name, str(root), notes=skipped + notes, backend=backend)
    for source in sources:
        kind = classify(source)
        add(result, source, kind, strategy)
        if kind == "db" and wants_twin(source):
            add(result, twin_of(source), "chunk", strategy)
    for member in extra:  # pipeline tables are already built; the job documents still need embedding
        big = member["connector"] == "sql_big"
        add(result, member, "db" if big else "chunk", strategy, done=big, reported=False)
    return result


PLANS = {"both": "Database + chunks", "database": "Database only", "chunks": "Chunks only"}
EMBED_WARN_ROWS = 20_000  # above this a table takes minutes to embed, so the choice is shown with its cost
SECONDS_PER_ROW = 0.005  # about 8 rows per chunk and 40 ms per chunk with the local embedding model


def table_files(scan: Scan) -> list[str]:
    """Labels of the data files whose use (database, chunks or both) the user can choose."""
    names = set(scan.units) | set(scan.hidden)
    return [label for label in sorted(names, key=lambda n: (scan.units.get(n) or scan.hidden[n]).order)
            if (scan.units.get(label) or scan.hidden[label]).kind == "db" and not label.endswith(TEXT_SUFFIX)]


def table_plan(scan: Scan, label: str) -> str:
    """"both", "database" or "chunks" for one data file."""
    twin = label + TEXT_SUFFIX
    has_db, has_twin = label in scan.units, twin in scan.units
    return "both" if has_db and has_twin else "chunks" if has_twin else "database"


def table_rows(scan: Scan, label: str) -> int:
    unit = scan.units.get(label) or scan.hidden[label]
    if unit.rows is None:
        try:
            unit.rows = max(0, count_rows(Path(unit.member["path"])) - 1)  # the header line is not a record
        except (OSError, ValueError):
            unit.rows = 0
    return unit.rows


def recommended_plan(scan: Scan, label: str) -> str:
    """The sizing rule, shown as the default. Parquet and very large files are data only."""
    unit = scan.units.get(label) or scan.hidden[label]
    return "both" if wants_twin(unit.member) else "database"


def can_chunk(scan: Scan, label: str) -> bool:
    unit = scan.units.get(label) or scan.hidden[label]
    return Path(unit.member["path"]).suffix.lower() in TEXT_TABLE_SUFFIXES


def embed_cost(scan: Scan, label: str) -> str:
    """A warning when narrating this table means a long embedding run. Empty when it is quick."""
    rows = table_rows(scan, label)
    if rows <= EMBED_WARN_ROWS:
        return ""
    minutes = max(1, round(rows * SECONDS_PER_ROW / 60))
    note = f"{rows:,} rows: embedding takes about {minutes} min on this machine."
    if rows > MAX_NARRATED_ROWS:
        note += f" Only the first {MAX_NARRATED_ROWS:,} rows would be narrated."
    return note


def set_plan(scan: Scan, label: str, plan: str) -> None:
    """Choose what happens to one data file: load it into the database, chunk and embed it, or both.

    The sizing rule only proposes a default. A table converted from JSON may be better as text however long it is."""
    if plan not in PLANS:
        raise ValueError(f"Choose one of: {', '.join(PLANS.values())}.")
    if label not in table_files(scan):
        raise ValueError(f"{label} is not a data file.")
    if plan != "database" and not can_chunk(scan, label):
        raise ValueError(f"{label} can only be loaded into the database.")
    twin = label + TEXT_SUFFIX
    pool = {**scan.hidden, **scan.units}
    wanted = {label} if plan in {"both", "database"} else set()
    if plan in {"both", "chunks"}:
        if twin not in pool:
            main = pool[label]
            twin_unit = Unit(describe(twin_of(main.member), DEFAULT_STRATEGY, "chunk"), twin_of(main.member), "chunk",
                             order=main.order)
            pool[twin] = twin_unit
        wanted.add(twin)
    if plan == "chunks":
        wanted.discard(label)
    scan.units = {n: u for n, u in sorted(pool.items(), key=lambda item: (item[1].order, item[0])) if n in wanted or not _owned(n, label)}
    scan.hidden = {n: u for n, u in pool.items() if n not in scan.units}


def _owned(name: str, label: str) -> bool:
    return name in {label, label + TEXT_SUFFIX}


def set_chunking(scan: Scan, label: str, strategy: str) -> None:
    """Choose the chunking strategy for one file that is searched by meaning. Takes effect on the next embed."""
    unit = scan.units[label]
    if unit.kind != "chunk":
        raise ValueError(f"{label} is not chunked, so it has no chunking strategy.")
    unit.row.chunking = strategy
    unit.row.technique = chunk_technique(unit.member["connector"], strategy)
    if unit.done:  # a different strategy means a different index
        unit.done, unit.row.status, unit.row.progress = False, "waiting", 0.0


def proposed_metadata(scan: Scan, label: str) -> dict:
    """The document tags the app would use for one chunked file (title, type, period) and the headings it found.
    Read once and kept on the unit; a person can accept it or correct it with `set_metadata`."""
    from .metadata import propose
    unit = scan.units[label]
    if unit.kind != "chunk":
        raise ValueError(f"{label} is not chunked, so it has no metadata tags.")
    if unit.proposal is None:
        unit.proposal = propose(Path(unit.member["path"]), unit.member["connector"])
    return unit.proposal


def set_metadata(scan: Scan, label: str, values: dict) -> None:
    """Save the corrected tags for one file. Only values that differ from the proposal are kept as corrections."""
    from .metadata import clean_override
    unit = scan.units[label]
    proposal = proposed_metadata(scan, label)
    changed = {k: v for k, v in clean_override(values).items() if v != proposal.get(k)}
    if changed == (unit.member.get("metadata") or {}):
        return
    if changed:
        unit.member["metadata"] = changed
    else:
        unit.member.pop("metadata", None)
    if unit.done:  # different tags mean a different embedded text, so the index is rebuilt
        unit.done, unit.row.status, unit.row.progress = False, "waiting", 0.0


def scaled(progress: Progress | None, low: float, high: float) -> Progress:
    """Map a 0..1 progress callback into the low..high part of a longer one."""
    return lambda message, fraction: progress(message, low + (high - low) * min(fraction, 1.0)) if progress else None


def load(scan: Scan, labels=None, *, progress: Progress | None = None, on_file: FileStep | None = None) -> None:
    """Load data files into DuckDB: large ones as SQL members, small ones as tables."""
    say = progress or (lambda message, fraction: None)
    units = [u for u in scan.pick({"db", "table"}, labels) if not u.done]
    for number, unit in enumerate(units):
        row = unit.row
        say(f"{row.label} · loading", number / len(units))
        row.status = "loading"
        on_file and on_file(row)
        if unit.kind == "db":
            try:
                unit.member = to_big(unit.member, index_dir() / "big")
                unit.done, row.progress, row.status = True, 1.0, "loaded"
                scan.notes.append(FileReport(row.label, "ready", "large file: answered with text-to-SQL"))
            except (OSError, ValueError) as error:  # stay searchable: treat it as a small data file
                scan.notes.append(FileReport(row.label, "text only", f"could not prepare for SQL: {error}"))
                unit.kind = "table"
                twin = twin_of(unit.member)
                if twin["label"] not in scan.units:
                    add(scan, twin, "chunk", row.chunking or DEFAULT_STRATEGY)
        if unit.kind == "table":
            failures = load_tables([unit.member])
            if error := failures.get(row.label):
                unit.error, row.status = error, "text only"
                scan.notes.append(FileReport(row.label, "text only", error))
            else:
                unit.done, row.progress, row.status = True, 1.0, "loaded"
        on_file and on_file(row)
    say("Loaded", 1.0)
    save(scan)


def embed(scan: Scan, labels=None, *, progress: Progress | None = None, on_file: FileStep | None = None) -> int:
    """Chunk and embed the files that are searched by meaning, each with the strategy shown on its row."""
    say = progress or (lambda message, fraction: None)
    units = [u for u in scan.pick({"chunk"}, labels)]
    if not units:
        return 0
    for unit in units:
        unit.member = dict(unit.member, chunking=unit.row.chunking or DEFAULT_STRATEGY)
    by_label = {u.row.label: u for u in units}

    def on_index(source, number, total, stage, done, count):
        unit = by_label[source["label"]]
        row = unit.row
        say(f"{row.label} · {stage}", (number - 1 + (done / count if count else 0)) / total)
        row.status = {"start": "reading", "embed": "embedding", "complete": "done"}.get(stage, "preparing")
        row.progress = 1.0 if stage == "complete" else (done / count if count and stage == "embed" else row.progress)
        row.passages = count or row.passages
        on_file and on_file(row)

    collection = RAGCollection([u.member for u in units], DEFAULT_STRATEGY, configured(True), configured(False),
                               cache_dir=index_dir(), vector_backend=scan.backend)
    summaries = collection.index(progress=on_index)
    total = 0
    for item in summaries:
        unit = by_label[item["source"]["label"]]
        if error := item.get("error"):
            unit.error, unit.row.status = error, "failed"
        else:
            unit.done, unit.row.progress, unit.row.status = True, 1.0, "done"
            unit.row.passages = item["chunk_count"]
            total += item["chunk_count"]
        on_file and on_file(unit.row)
    say("Embedded", 1.0)
    save(scan)
    return total


def save(scan: Scan) -> Dataset | None:
    """Save the dataset with every unit that is done, keeping members saved earlier from the same folder."""
    done = [u.member for u in scan.units.values() if u.done]
    if not done:
        return None
    existing = saved_datasets().get(scan.name)
    if existing and existing.location == str(Path(scan.root)):
        fresh = {m["label"] for m in done}
        done = [m for m in existing.members if m["label"] not in fresh] + done
    strategies = sorted({m.get("chunking") for m in done if m.get("chunking")}) or [DEFAULT_STRATEGY]
    dataset = Dataset.capture(scan.name, scan.root, done, configured(True), strategies, scan.backend)
    dataset.save(update=bool(existing and existing.location == dataset.location))
    return dataset


def report(scan: Scan, chunks: int = 0) -> IngestReport:
    """The per-file summary shown after a build."""
    result = IngestReport(scan.name, list(scan.notes), chunks)
    for label, unit in scan.units.items():
        if label.endswith(TEXT_SUFFIX):
            if unit.error:
                parent = next((f for f in result.files if f.label == label.removesuffix(TEXT_SUFFIX)), None)
                if parent:
                    parent.detail = f"no searchable text: {unit.error}"
                else:
                    result.files.append(FileReport(label, "skipped", unit.error))
            continue
        if not unit.reported or unit.kind == "db":
            continue
        if unit.kind == "table":
            result.files.append(FileReport(label, "ready" if unit.done else "text only", unit.error))
        elif unit.done:
            result.files.append(FileReport(label, "ready"))
        else:
            result.files.append(FileReport(label, "skipped", unit.error))
    return result


def ingest(folder: str, name: str | None = None, *, progress: Progress | None = None,
           strategy: str = DEFAULT_STRATEGY, backend: str = "memory",
           on_plan: Callable[[list[PlanRow]], None] | None = None, on_file: FileStep | None = None) -> IngestReport:
    """Build (or refresh) a dataset from `folder` with the defaults. Safe to run again: unchanged files are reused."""
    say = progress or (lambda message, fraction: None)
    say("Finding files…", 0.02)
    planned = scan(folder, name, strategy, backend)
    on_plan and on_plan(planned.rows)
    load(planned, progress=scaled(progress, 0.06, 0.2), on_file=on_file)
    chunks = embed(planned, progress=scaled(progress, 0.2, 0.98), on_file=on_file)
    say("Ready", 1.0)
    return report(planned, chunks)


def open_collection(name: str, *, think: bool | None = None) -> RAGCollection:
    """Reopen a saved dataset for questions, the same way the Ask page does."""
    from .datasets import resolve_sources
    dataset = saved_datasets().get(name)
    if dataset is None:
        raise ValueError(f"No saved dataset named {name!r}. Known datasets: {', '.join(saved_datasets()) or 'none'}.")
    members = [m for m in resolve_sources(dataset) if not m.get("issue")]
    return RAGCollection(members, dataset.methods[0], dataset.model, configured(False), cache_dir=index_dir(),
                         vector_backend=dataset.backend, think=think, scope=name)
