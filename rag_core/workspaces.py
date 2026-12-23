"""A workspace is a named group of datasets searched together. It reuses their indexes; nothing is re-embedded."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from tempfile import NamedTemporaryFile

from .datasets import Dataset, index_dir, resolve_sources, saved_datasets


MAX_RESULTS = 12  # more would crowd the local model's context


def _file():
    return index_dir() / "data" / "workspaces.json"


def saved_workspaces() -> dict[str, list[str]]:
    try:
        found = json.loads(_file().read_text(encoding="utf-8"))
        return {name: list(parts) for name, parts in found.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def _write(spaces: dict) -> None:
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(spaces, tmp, ensure_ascii=False, indent=2)
    path.parent.joinpath(tmp.name).replace(path)


def save_workspace(name: str, datasets: list[str]) -> None:
    """Create or replace a workspace. Its datasets must share one embedding model."""
    name, saved = name.strip(), saved_datasets()
    if not name or len(name) > 100 or not name.isprintable():
        raise ValueError("Enter a workspace name of 1 to 100 characters.")
    if not datasets or any(d not in saved for d in datasets):
        raise ValueError("Choose at least one saved dataset.")
    if len({saved[d].model for d in datasets}) > 1:
        raise ValueError("These datasets use different embedding models. Rebuild them with one model first.")
    _write({**saved_workspaces(), name: list(dict.fromkeys(datasets))})


def _limits() -> dict:
    try:
        return dict(json.loads((index_dir() / "data" / "retrieval.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return {}


def results_limit(name: str) -> int | None:
    """Passages to retrieve per question for a workspace or dataset, or None for the standard number."""
    value = _limits().get(name)
    return value if isinstance(value, int) and 2 <= value <= MAX_RESULTS else None


def save_results_limit(name: str, value: int) -> None:
    if not 2 <= int(value) <= MAX_RESULTS:
        raise ValueError(f"Retrieve between 2 and {MAX_RESULTS} results.")
    path = index_dir() / "data" / "retrieval.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**_limits(), name: int(value)}, ensure_ascii=False, indent=2), encoding="utf-8")


def delete_workspace(name: str) -> None:
    """Remove the grouping only. Datasets and indexes stay."""
    _write({n: parts for n, parts in saved_workspaces().items() if n != name})


@dataclass
class Workspace(Dataset):
    """Looks like a dataset to the Ask page; its sources come from several datasets."""

    parts: list[Dataset] = field(default_factory=list)

    def validate(self):
        if not self.parts:
            raise ValueError("This workspace has no datasets left.")
        for part in self.parts:
            part.validate()

    def resolve(self) -> list[dict]:
        """Every member of every dataset, labelled "dataset/file" so citations say where they came from."""
        rows, seen = [], set()
        for part in self.parts:
            for row in resolve_sources(part):
                key = (row["path"], row["connector"])
                if key in seen:
                    continue
                seen.add(key)
                rows.append(dict(row, label=f"{part.name}/{row['label']}", dataset=part.name,
                                 chunking=row.get("chunking") or part.methods[0]))
        return rows


def open_workspaces() -> dict[str, Workspace]:
    saved, found = saved_datasets(), {}
    for name, wanted in saved_workspaces().items():
        parts = [saved[d] for d in wanted if d in saved]
        if parts and len({p.model for p in parts}) == 1:
            found[name] = Workspace(name, "", [m for p in parts for m in p.members], parts[0].model,
                                    parts[0].methods[:1], parts[0].backend, parts)
    return found
