"""From a folder of files to a project you can ask.

    scan(folder)                 what each file will become; loads and embeds nothing
    build(folder, name, choices) do it, and save the dataset. Unchanged files are reused, so building again is quick

The rule: if data means something, chunk and embed it; if you filter or total it, keep it as a table and ask in SQL.
Tables up to 100,000 rows get both.

    python -m rag.ingest data/mas610 [--name NAME]
"""

import argparse
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
import shutil

from .chunking import DEFAULT_STRATEGY, version_for
from .config import EMBEDDER, load_env, permitted, ready
from .datasets import Dataset, check_name, saved_datasets, table_folder
from .index import Index
from .readers import ROWS_AS_TEXT, SQL, detect
from .tables import GLOSSARY_SUFFIXES, SQL_ONLY_ROWS, count_rows, glossary_for, prepare

MAX_FILES = 5_000
IGNORED = {"__pycache__", "node_modules", "venv", "dist", "build"}
USES = ("both", "database", "chunks", "skip")  # for a table; a document is "chunks" or "skip"
SLOW_ROWS, SLOW_BYTES = 20_000, 2_000_000  # above these the choice is shown with its cost
SECONDS_PER_ROW = 0.005  # about 8 rows per passage and 40 ms per passage with the local model
Progress = Callable[[str, float], None]  # message, fraction 0..1


@dataclass
class File:
    label: str
    path: str
    format: str
    reader: str
    use: str
    uses: tuple = ("chunks", "skip")
    rows: int | None = None
    chunking: str = DEFAULT_STRATEGY
    note: str = ""


@dataclass
class Result:
    label: str
    status: str  # "ready", "text only", "skipped" or "failed"
    passages: int = 0
    tables: int = 0
    detail: str = ""


def scan(folder: str) -> tuple[list[File], list[str]]:
    """(files with a proposed use, notes about files that were left out)."""
    root = Path(folder).expanduser().resolve()
    if not permitted(root) or not root.is_dir():
        raise ValueError(f"There is no readable folder at {root}.")
    paths = []
    for path in root.rglob("*"):
        parts = path.relative_to(root).parts
        if path.is_file() and permitted(path) and not any(p.startswith((".", "~$")) or p in IGNORED for p in parts):
            paths.append(path)
            if len(paths) > MAX_FILES:
                raise ValueError(f"This folder has more than {MAX_FILES:,} files. Choose a narrower one.")
    files, notes = [], []
    for path in sorted(paths):
        label = path.relative_to(root).as_posix()
        if path.name.endswith((".narrate.txt", *GLOSSARY_SUFFIXES[1:])):
            continue  # instructions for a table, not a source
        found = detect(path)
        if found is None:
            notes.append(f"{label}: this format cannot be read, so it is left out.")
            continue
        reader, kind = found
        if reader != SQL:
            file = File(label, str(path), kind, reader, "chunks")
            if reader == "text" and (size := path.stat().st_size) > SLOW_BYTES:
                file.note = f"{size / 1e6:.0f} MB of text takes about {max(1, round(size / 1200 * 0.04 / 60))} min to embed."
            files.append(file)
            continue
        try:
            rows = max(0, count_rows(path) - (path.suffix.lower() in ROWS_AS_TEXT))  # the header is not a record
        except Exception as exc:
            notes.append(f"{label}: could not be opened ({type(exc).__name__}), so it is left out.")
            continue
        if kind == "JSON":  # a list of records is a table; a nested document is better read as text
            files.append(File(label, str(path), kind, reader, "both" if path.stat().st_size <= SLOW_BYTES else "database", USES))
            continue
        text = path.suffix.lower() in ROWS_AS_TEXT
        file = File(label, str(path), kind, reader, "both" if text and rows <= SQL_ONLY_ROWS else "database",
                    USES if text else ("database", "skip"), rows)
        if text and rows > SLOW_ROWS:
            file.note = f"Embedding {rows:,} rows takes about {max(1, round(rows * SECONDS_PER_ROW / 60))} min."
        files.append(file)
    if not files:
        raise ValueError("No readable files were found in that folder.")
    return files, notes


def choose(files: list[File], choices: dict[str, dict]) -> list[File]:
    """Apply {label: {"use", "chunking"}} to a scan, refusing what a file cannot do."""
    known = {f.label: f for f in files}
    for label, choice in choices.items():
        if label not in known:
            raise ValueError(f"{label} is not in this folder. Scan it again.")
        file = known[label]
        file.use, file.chunking = choice.get("use", file.use), choice.get("chunking", file.chunking)
        if file.use not in file.uses:
            raise ValueError(f"{label} can be: {', '.join(file.uses)}.")
        version_for(file.chunking)
    return [f for f in files if f.use != "skip"]


def build(folder: str, name: str | None = None, choices: dict[str, dict] | None = None,
          progress: Progress | None = None) -> list[Result]:
    """Load the tables, embed the documents, save the dataset. One bad file never stops the others."""
    root = Path(folder).expanduser().resolve()
    name, say = check_name(name or root.name), progress or (lambda message, fraction: None)
    existing = saved_datasets().get(name)
    if existing and existing.location != str(root):
        raise ValueError(f"The name {name!r} is used by {existing.location}. Choose another name.")
    say("Finding files", 0.0)
    files, _ = scan(folder)
    files = choose(files, choices or {})
    if not files:
        raise ValueError("Every file is set to skip. Choose at least one.")
    if not ready(EMBEDDER) and any(f.use in ("both", "chunks") for f in files):
        raise ValueError("The embedding model is not in .models/. See the README for the download.")
    members, results = [], []
    for number, file in enumerate(files):
        def step(done, total):
            say(f"{file.label} · embedding {done:,} of {total:,}", (number + done / total) / len(files))

        say(f"{file.label} · reading", number / len(files))
        path, result = Path(file.path), Result(file.label, "ready")
        base = {"path": file.path, "label": file.label, "format": file.format, "connector": file.reader}
        reader = file.reader
        if file.use in ("both", "database"):
            try:
                tables = prepare(path, table_folder(name) / _safe(file.label))
                members.append(dict(base, tables=[asdict(t) for t in tables], glossary=glossary_for(path)))
                result.tables = len(tables)
            except (OSError, ValueError) as exc:  # still searchable: read it as text
                result.status, result.detail = "text only", f"Not a table: {exc}"
                file.use = "chunks"
        if file.use in ("both", "chunks"):
            if reader == SQL:
                reader = "table_text" if path.suffix.lower() in ROWS_AS_TEXT else "text"
            member = dict(base, connector=reader, chunking=file.chunking)
            if file.reader == SQL:
                member["label"] += " (rows)" if reader == "table_text" else " (text)"
            try:
                result.passages = len(Index(path, reader, file.chunking).build(step))
                members.append(member)
            except (OSError, ValueError) as exc:
                result.detail = " ".join(filter(None, (result.detail, str(exc))))
                result.status = "ready" if result.tables else "failed"
        results.append(result)
    if not members:
        raise ValueError("No file could be read. " + " ".join(r.detail for r in results[:3]))
    Dataset(name, str(root), members).save()
    kept = {_safe(f.label) for f in files}
    for old in table_folder(name).glob("*"):  # tables of files that are no longer part of the project
        if old.name not in kept:
            shutil.rmtree(old, ignore_errors=True)
    say("Ready", 1.0)
    return results


def _safe(label: str) -> str:
    return label.replace("/", "__")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a project from a folder of files.")
    parser.add_argument("folder")
    parser.add_argument("--name", help="project name; the folder name when left out")
    args = parser.parse_args()
    load_env()
    try:
        results = build(args.folder, args.name, progress=lambda m, f: print(f"\r{f:4.0%} {m[:90]:90}", end="", flush=True))
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from None
    print()
    for r in results:
        print(f"{r.status:10} {r.label}  {r.tables} tables, {r.passages:,} passages  {r.detail}")


if __name__ == "__main__":
    main()
