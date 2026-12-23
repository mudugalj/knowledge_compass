"""Plan and remove only app-owned index files that no remaining dataset uses."""

from dataclasses import dataclass
import json
from pathlib import Path

from .datasets import Dataset, _directory, _index_header, _manifest, existing_indexes, index_dir, saved_datasets
from .index_cache import digest, file_version
from .vectors.chroma import collection_name, local_client, snapshot_id


@dataclass(frozen=True)
class Removal:
    label: str
    dataset: Dataset
    saved: bool
    exclusive: tuple
    shared: int


def _references(ds):
    for row in ds.members:
        if row.get("import_id") or row["connector"] == "csv_large":
            continue
        for method in ds.methods:
            yield str(Path(row["path"])), row["connector"], ds.model, method


def plan_removal(label: str) -> Removal:
    """Count shared references across all manifests, including those outside the current roots."""
    saved = saved_datasets()
    item = saved.get(label) or existing_indexes(saved).get(label)
    if not item:
        raise ValueError("Dataset unavailable. Refresh the page.")
    target = set(_references(item))
    shared = set()
    for path in _directory().glob("*.json"):
        if label in saved and path == _manifest(label):
            continue
        try:
            other = Dataset(**json.loads(path.read_text(encoding="utf-8")))
            shared.update(_references(other))
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise ValueError("A dataset file cannot be read. Check it before deleting shared indexes.") from exc
    # A PDF metadata view can reuse a pre-existing untagged snapshot.
    for path, connector, model, method in list(shared):
        if connector in {"pdf_images", "pdf_text"} and method in {"fixed+metadata", "semantic+metadata"}:
            shared.add((path, connector, model, method.split("+")[0]))
    owned, retained = [], 0
    for path in sorted(index_dir().glob("rag_index_*.json")):
        if path.is_symlink() or not any(path.name.startswith(f"rag_index_{digest(src)[:10]}_{kind}_")
                                        for src, kind, _, _ in target):
            continue
        version = tuple(file_version(path))
        try:
            info = _index_header(path, version)
            key = (info["source"], info["connector"], info["embedding_model"], info["chunking_strategy"])
        except (ValueError, TypeError, KeyError, OSError) as exc:
            raise ValueError("Cannot verify ownership of an index. Repair it before deleting.") from exc
        if key not in target:
            continue
        if key in shared:
            retained += 1
            continue
        inode, size, modified = version
        snapshot = str((info.get("source_digest"), path, inode, modified, size))
        owned.append((path, version, collection_name(snapshot)))
    return Removal(label, item, label in saved, tuple(owned), retained)


def delete_dataset(plan: Removal):
    """Recheck the preview immediately before deletion. Never delete a source file or SQL table."""
    if plan_removal(plan.label) != plan:
        raise ValueError("The dataset or indexes changed. Review the deletion again.")
    base = index_dir()
    if plan.exclusive and (base / ".rag_chroma").is_dir():
        ids = {snapshot_id(path) for path, _, _ in plan.exclusive}
        names = {name for _, _, name in plan.exclusive}
        client = local_client(base)
        for collection in client.list_collections():
            if collection.name in names or (collection.metadata or {}).get("rag_index") in ids:
                client.delete_collection(collection.name)
    for path, version, _ in plan.exclusive:
        if path.parent != base or path.is_symlink() or tuple(file_version(path)) != version:
            raise ValueError("An index changed. Refresh before trying again.")
        path.with_suffix(".status").unlink(missing_ok=True)
        path.unlink()
    if plan.saved:
        _manifest(plan.label).unlink()
    _index_header.cache_clear()

