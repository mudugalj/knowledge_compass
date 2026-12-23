"""Local dataset manifests point to existing files and indexes, never copies of vectors."""

from dataclasses import asdict, dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from rag_chunking import version_for
from .connectors import CONNECTORS
from .connectors.capabilities import detect
from .index_cache import digest, file_version
from .local_models import EMBEDDERS, configured, disk_mode, model_name
from .tables.storage import checksum, lookup_import
from .policy import permitted
from .vectors import BACKENDS


def index_dir() -> Path:
    """Use the same directory as the CLI by default. Tests use an isolated workspace."""
    return Path(os.getenv("RAG_INDEX_DIR") or Path(__file__).resolve().parents[1] / ".rag").expanduser().resolve()


def _directory() -> Path:
    return index_dir() / "data" / "datasets"


def _manifest(name: str) -> Path:
    # Names are display labels, never filesystem paths.
    return _directory() / (digest(name.strip().casefold()) + ".json")


def _visible(row: dict) -> bool:
    if row["connector"] == "mysql":
        db = os.getenv("RAG_MYSQL_DATABASE")
        return bool(db and os.getenv("RAG_MYSQL_HOST") and row["path"] == f"mysql://{db}")
    return Path(row["path"]).is_absolute() and permitted(row["path"])


@dataclass
class Dataset:
    """Members are an explicit selection. Reopening never adds new files from a folder."""

    name: str
    location: str
    members: list[dict]
    model: str
    methods: list[str]
    backend: str

    @classmethod
    def capture(cls, name, location, sources, model, methods, backend):
        members = []
        for src in sources:
            row = {key: src[key] for key in ("path", "label", "format", "connector")}
            if src.get("description"):
                row["description"] = src["description"].strip()
            if src.get("metadata"):  # document tags the user corrected before embedding
                row["metadata"] = src["metadata"]
            if src.get("chunking"):  # the strategy chosen for this file; others use the dataset default
                row["chunking"] = src["chunking"]
            for key in ("tables", "glossary"):  # big data members carry their DuckDB tables
                if src.get(key):
                    row[key] = src[key]
            if src.get("binding"):
                row["import_id"] = src["binding"]["import_id"]
            members.append(row)
        root = str(Path(location).expanduser().absolute()) if location else ""
        return cls(name.strip(), root, members, model, list(methods), backend)

    def validate(self):
        if not self.name.strip() or len(self.name) > 100 or not self.name.isprintable():
            raise ValueError("Enter a dataset name of 1 to 100 characters.")
        if not self.members or not self.methods or not self.model or self.backend not in BACKENDS:
            raise ValueError("Choose sources and indexing settings first.")
        for method in self.methods:
            version_for(method)
        for row in self.members:
            if row.get("chunking"):
                version_for(row["chunking"])
            if (row["connector"] not in CONNECTORS or row["connector"] == "sql_table"
                    or not row["label"] or not row["format"] or not _visible(row)):
                raise ValueError("A dataset member is outside the available sources.")
        if self.location and not permitted(self.location):
            raise ValueError("Dataset folder is outside the configured source roots.")

    def save(self, *, update=False):
        """Publish atomically. Never replace an unrelated dataset with a similar name."""
        self.validate()
        path = _manifest(self.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            temporary = Path(tmp.name)
            json.dump(asdict(self), tmp, ensure_ascii=False, indent=2)
        try:
            if update:
                previous = json.loads(path.read_text(encoding="utf-8"))
                if previous["location"] != self.location or previous["name"] != self.name:
                    raise ValueError("Choose a different name for a different source location.")
                temporary.replace(path)
            else:
                try:
                    os.link(temporary, path)
                except FileExistsError:
                    raise ValueError("That dataset name is in use. Open it to edit or choose another name.") from None
        finally:
            temporary.unlink(missing_ok=True)


def saved_datasets() -> dict[str, Dataset]:
    """Newest saves first. An unreadable or out-of-scope manifest cannot expose its members."""
    saved = {}
    for path in sorted(_directory().glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            item = Dataset(**json.loads(path.read_text(encoding="utf-8")))
            item.validate()
            if _manifest(item.name) == path:
                saved[item.name] = item
        except (OSError, AttributeError, TypeError, KeyError, ValueError):
            continue
    return saved


@lru_cache(maxsize=1024)
def _index_header(path: Path, version: tuple):
    """Read the small status file or just the first record of a pre-dataset snapshot."""
    try:
        info = json.loads(path.with_suffix(".status").read_text(encoding="utf-8"))
        if info.get("version") == list(version) and info.get("source") and info.get("chunking_strategy"):
            return info
    except (OSError, ValueError, AttributeError):
        pass
    # Older indexes only stored the source inside each chunk. Never load all their vectors here.
    with path.open("rb") as stream:
        header, sep, chunks = stream.read(1024 * 1024).decode("utf-8", errors="ignore").partition('"chunks": [')
    if not sep:
        raise ValueError("Missing index header.")
    info = json.loads(header.rstrip().removesuffix(",") + "}")
    first, _ = json.JSONDecoder().raw_decode(chunks.lstrip())
    info["source"] = first["source"]
    return info


def existing_indexes(saved: dict[str, Dataset]) -> dict[str, Dataset]:
    """Offer unassigned indexes individually, never combine unrelated documents by default."""
    assigned = {(row["path"], row["connector"], ds.model, method)
                for ds in saved.values() for row in ds.members
                if not row.get("import_id") or row["connector"] == "table_text"
                for method in ds.methods}
    found = {}
    for path in sorted(index_dir().glob("rag_index_*.json")):
        try:
            info = _index_header(path, tuple(file_version(path)))
            source, connector = info["source"], info["connector"]
            model, method = info["embedding_model"], info["chunking_strategy"]
            version_for(method)
            if (source, connector, model, method) in assigned:
                continue
            if not path.name.startswith(f"rag_index_{digest(str(Path(source)))[:10]}_{connector}_"):
                continue
            if connector == "mysql":
                if source != f"mysql:/{os.getenv('RAG_MYSQL_DATABASE')}":
                    continue
                source = "mysql://" + os.environ["RAG_MYSQL_DATABASE"]
                label, fmt, location = "MySQL · " + os.environ["RAG_MYSQL_DATABASE"], "MySQL", ""
            else:
                file = Path(source)
                if not file.is_absolute() or not permitted(file):
                    continue
                label, location = file.name, source
                fmt = (detect(file) if file.is_file() else None) or (connector, connector)
                fmt = fmt[1]
            member = dict(path=source, connector=connector, label=label, format=fmt)
            key = (source, connector, model)
            if key in found:
                if method not in found[key].methods:
                    found[key].methods.append(method)
                continue
            item = Dataset(label, location, [member], model, [method], "memory")
            item.validate()
            found[key] = item
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            continue
    choices = {}
    for item in found.values():
        label = f"{item.name} · {model_name(item.model)}"
        base, i = label, 1
        while label in choices or label in saved:
            i += 1
            label = f"{base} ({i})"
        choices[label] = item
    return choices


def resolve_sources(ds):
    """Restore exactly the saved members, including the original SQL import revision."""
    ds.validate()
    if getattr(ds, "parts", None):  # a workspace resolves each of its datasets
        return ds.resolve()
    rows = []
    for member in ds.members:
        row = dict(member)
        path = Path(row["path"])
        row["size_bytes"] = 0
        if row["connector"] != "mysql":
            try:
                if not path.is_file():
                    row["issue"] = "Source unavailable"
                elif row.get("import_id"):
                    binding = lookup_import(path, row["import_id"])
                    if not binding or checksum(path) != binding["digest"]:
                        row["issue"] = "Review saved import"
                    else:
                        row["binding"] = binding
                elif row["connector"] == "sql_big":
                    if not all(Path(t["file"]).is_file() for t in row.get("tables", [])) or not row.get("tables"):
                        row["issue"] = "Rebuild this dataset"
                elif row["connector"] == "table_text":
                    pass  # a text twin of a data file; its type is checked when the file is read
                elif row["connector"] == "csv_small" and path.suffix.lower() == ".csv":
                    row["connector"] = "csv_large"
                elif row["connector"] in {"excel", "excel_data"} and path.suffix.lower() in {".xlsx", ".xlsm"}:
                    row["connector"] = detect(path)[0]
                elif detect(path, row["connector"]) != (row["connector"], row["format"]):
                    row["issue"] = "Source type changed"
                if not row.get("issue"):
                    row["size_bytes"] = path.stat().st_size
            except Exception:
                row["issue"] = "Cannot read source. Clean up the file and re-upload it."
        rows.append(row)
    return rows


def compatible_model(ds):
    return ds.model in EMBEDDERS if disk_mode() else ds.model == configured(True)
