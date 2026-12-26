"""Saved projects. A dataset is one built folder; a workspace is a named group of datasets searched together."""

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import shutil

from .chunking import version_for
from .collection import Collection
from .config import EMBEDDER, digest, index_dir, permitted
from .index import Index, write_json
from .readers import READERS, SQL


def _folder() -> Path:
    return index_dir() / "data" / "datasets"


def _key(name: str) -> str:
    return digest(name.strip().casefold())  # a name is a label, never a path


def table_folder(name: str) -> Path:
    """Converted worksheets of one dataset. Separate per dataset, so two projects may both have a data.xlsx."""
    return index_dir() / "big" / _key(name)[:16]


def check_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 100 or not name.isprintable():
        raise ValueError("Enter a name of 1 to 100 characters.")
    return name


@dataclass
class Dataset:
    """Points at the original files and their indexes; nothing is copied. Members are exactly the files you chose."""

    name: str
    location: str
    members: list[dict]
    model: str = EMBEDDER
    methods: list[str] = field(default_factory=lambda: ["fixed+metadata"])
    backend: str = "memory"

    def validate(self) -> None:
        check_name(self.name)
        if not self.members or not permitted(self.location):
            raise ValueError("Choose files inside the allowed folders.")
        for row in self.members:
            version_for(row.get("chunking") or self.methods[0])
            if row["connector"] not in {SQL, *READERS} or not Path(row["path"]).is_absolute() or not permitted(row["path"]):
                raise ValueError(f"{row['label']} is not an available source.")

    def save(self) -> None:
        self.validate()
        existing = saved_datasets().get(self.name)
        if existing and existing.location != self.location:
            raise ValueError(f"The name {self.name!r} is used by {existing.location}. Choose another name.")
        write_json(_folder() / f"{_key(self.name)}.json", asdict(self), indent=2)

    def sources(self) -> list[dict]:
        """Members with an `issue` when a file is gone or its converted tables are out of date."""
        rows = []
        for member in self.members:
            row, path = dict(member, chunking=member.get("chunking") or self.methods[0]), Path(member["path"])
            files = [Path(t["file"]) for t in member.get("tables", [])]
            if not path.is_file():
                row["issue"] = "file not found"
            elif row["connector"] == SQL and (not files or not all(f.is_file() for f in files)):
                row["issue"] = "build again"
            elif any(f != path and f.stat().st_mtime < path.stat().st_mtime for f in files):
                row["issue"] = "changed since the build"
            rows.append(row)
        return rows


@dataclass
class Workspace:
    name: str
    parts: list[Dataset]

    @property
    def model(self) -> str:
        return self.parts[0].model

    def sources(self) -> list[dict]:
        """Every member, labelled "dataset/file" so a citation says where it came from."""
        return [dict(row, label=f"{part.name}/{row['label']}", dataset=part.name)
                for part in self.parts for row in part.sources()]


def saved_datasets() -> dict[str, Dataset]:
    """Newest first. A file that cannot be read or is no longer allowed is left out."""
    saved = {}
    for path in sorted(_folder().glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            item = Dataset(**json.loads(path.read_text(encoding="utf-8")))
            item.validate()
            saved[item.name] = item
        except (OSError, AttributeError, TypeError, KeyError, ValueError):
            continue
    return saved


def saved_workspaces() -> dict[str, list[str]]:
    try:
        return {name: list(parts) for name, parts in
                json.loads((index_dir() / "data" / "workspaces.json").read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def save_workspace(name: str, datasets: list[str]) -> None:
    name, saved = check_name(name), saved_datasets()
    if name in saved:
        raise ValueError(f"{name!r} is already a dataset. Choose another name.")
    if not datasets or any(d not in saved for d in datasets):
        raise ValueError("Choose at least one saved dataset.")
    if len({saved[d].model for d in datasets}) > 1:
        raise ValueError("These datasets use different embedding models. Rebuild them with one model first.")
    write_json(index_dir() / "data" / "workspaces.json", {**saved_workspaces(), name: list(dict.fromkeys(datasets))}, indent=2)


def delete_workspace(name: str) -> None:
    """Remove the grouping only. Its datasets stay."""
    write_json(index_dir() / "data" / "workspaces.json",
               {n: parts for n, parts in saved_workspaces().items() if n != name}, indent=2)


def _index_files(dataset: Dataset) -> set[Path]:
    return {Index(Path(m["path"]), m["connector"], m.get("chunking") or dataset.methods[0], dataset.model).file
            for m in dataset.members if m["connector"] != SQL}


def delete_dataset(name: str) -> None:
    """Remove a dataset with the indexes and converted tables only it uses. Your source files are never touched."""
    saved = saved_datasets()
    if name not in saved:
        raise ValueError(f"No dataset named {name!r}.")
    target = saved.pop(name)
    shared = set().union(*(_index_files(d) for d in saved.values()))
    for file in _index_files(target) - shared:
        file.unlink(missing_ok=True)
        file.with_suffix(".status").unlink(missing_ok=True)  # written by earlier versions
    shutil.rmtree(table_folder(name), ignore_errors=True)
    (_folder() / f"{_key(name)}.json").unlink(missing_ok=True)


def find(name: str) -> Dataset | Workspace | None:
    saved, parts = saved_datasets(), saved_workspaces().get(name)
    if parts:
        found = [saved[d] for d in parts if d in saved]
        return Workspace(name, found) if found and len({d.model for d in found}) == 1 else None
    return saved.get(name)


def open_project(name: str, model: str | None = None) -> Collection:
    """Open a dataset or workspace for questions."""
    found = find(name)
    if found is None:
        raise ValueError(f"No project named {name!r}. Build one on the Data page.")
    sources = found.sources()
    if broken := [f"{s['label']} ({s['issue']})" for s in sources if s.get("issue")]:
        raise ValueError(f"Build this project again on the Data page: {', '.join(broken[:5])}.")
    return Collection(sources, model, embedding=found.model, scope=name)
