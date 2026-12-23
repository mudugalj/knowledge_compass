"""Versioned JSON snapshots shared by the CLI, Streamlit and both vector engines."""

import hashlib
import json
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from rag_chunking import version_for


class Status(StrEnum):
    LIVE = "Live · DuckDB"
    TABLE = "Live · saved table"
    READY = "Ready · saved"
    NEW = "New · needs indexing"
    SETTINGS = "Different settings · needs indexing"
    CHANGED = "Changed · reindex"
    INVALID = "Unreadable index · reindex"
    MISSING = "Source unavailable"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


@lru_cache(maxsize=512)
def file_digest(path, identity):
    """Reuse the checksum on widget reruns until the file's stat identity changes."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_digest(config, path):
    if config.connector == "mysql":
        from .connectors.db_config import DatabaseConfig
        db = DatabaseConfig.from_env()
        return digest(f"{db.mysql_host}:{db.mysql_port}/{db.mysql_database}/{db.mysql_user}")
    from .policy import require_source
    require_source(path)
    info = path.stat()
    return file_digest(path, (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size))


def embedding_identity(model):
    from .local_models import revision
    try:
        return revision(model)
    except ValueError:
        return f"{model}:missing"


# Bump a reader's version when what it emits changes, so saved indexes rebuild instead of serving old text.
READER_VERSIONS = {"table_text": "narrative-v2"}


def fingerprint(config, checksum):
    """Search backend and answer model do not change document embeddings."""
    details = (
        f"V{config.rag_version}:{checksum}:{config.connector}:{config.chunking_strategy}:"
        f"{version_for(config.chunking_strategy)}:{embedding_identity(config.embedding_model)}:"
        f"{config.chunk_chars}:{config.overlap_chars}"
    )
    if config.metadata:  # corrected tags change the embedded text, so they need their own index
        details += ":meta-" + digest(config.metadata)[:8]
    if config.connector in {"xml", "excel", "markdown"}:
        details += ":anchors-v3"
    if config.connector in {"xml", "markdown", "csv_small"} or "+metadata" in config.chunking_strategy:
        details += ":location-v2"
    if config.connector == "markdown":
        details += ":front-matter-v1"
    if config.connector in READER_VERSIONS:
        details += ":" + READER_VERSIONS[config.connector]
    return digest(details)


def cache_path(config, source):
    directory = config.cache_dir or Path(__file__).resolve().parents[1]
    source_id = digest(str(source.expanduser()))[:10]
    model_id = digest(embedding_identity(config.embedding_model))[:8]
    strategy = config.chunking_strategy
    return directory / f"rag_index_{source_id}_{config.connector}_{model_id}_{strategy}_{version_for(strategy)}.json"


def missing_status(path):
    """A source with another saved method needs a new index for these settings."""
    prefix = "_".join(path.name.split("_")[:3]) + "_"
    return Status.SETTINGS if any(path.parent.glob(prefix + "*.json")) else Status.NEW


def read(path, config, checksum):
    """Validate the complete snapshot before exposing any records."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["fingerprint"] != fingerprint(config, checksum):
            if saved.get("source_digest") == checksum:
                return Status.SETTINGS, None
            return Status.CHANGED, None
        rows = saved["chunks"]
        dim = validate_rows(rows)
        saved["stats"] = dict(saved.get("stats", {}), chunk_count=len(rows), embedding_dimension=dim)
        return Status.READY, saved
    except FileNotFoundError:
        return missing_status(path), None
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        return Status.INVALID, None


def save(path, config, checksum, rows, stats, checkpoint=None):
    """Atomic replacement keeps the previous snapshot usable if a write fails."""
    validate_rows(rows)
    payload = {
        "rag_version": config.rag_version, "connector": config.connector,
        "chunking_strategy": config.chunking_strategy,
        "chunking_version": version_for(config.chunking_strategy),
        "embedding_model": config.embedding_model, "source_digest": checksum, "fingerprint": fingerprint(config, checksum),
        "stats": stats, "chunks": rows,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        temp_path.write_text(json.dumps(payload), encoding="utf-8")
        if checkpoint:
            checkpoint()
        stamp = {"version": file_version(temp_path), "fingerprint": payload["fingerprint"],
                 "stats": stats, "format": 2, "connector": config.connector,
                 "source": rows[0].get("source"), "chunking_strategy": config.chunking_strategy,
                 "source_digest": checksum,
                 "embedding_model": config.embedding_model}
        temp_path.replace(path)
        try:
            with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as meta:
                json.dump(stamp, meta)
            Path(meta.name).replace(path.with_suffix(".status"))
        except OSError:
            pass
    finally:
        temp_path.unlink(missing_ok=True)


def validate_rows(rows):
    """Fail before publishing corrupt indexes or loading damaged vectors."""
    import math
    if not rows or not rows[0]["vector"]:
        raise ValueError("Empty document or embedding.")
    dim = len(rows[0]["vector"])
    ids = set()
    for row in rows:
        key = row["chunk_id"]
        vector = row["vector"]
        if not key or key in ids or not row["text"].strip():
            raise ValueError("Missing text or duplicate chunk ID.")
        if len(vector) != dim or not all(math.isfinite(v) for v in vector):
            raise ValueError("Invalid embedding dimensions or nonfinite values.")
        ids.add(key)
    return dim


def file_version(path):
    info = path.stat()
    return [info.st_ino, info.st_size, info.st_mtime_ns]


def summary(path, config, checksum):
    """A stale or missing sidecar simply falls back to full validation."""
    try:
        info = json.loads(path.with_suffix(".status").read_text())
        if info["version"] == file_version(path) and info["fingerprint"] == fingerprint(config, checksum):
            return info["stats"]
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return None


def reusable_vectors(path, config):
    """The former source digest may differ. Encoder, chunk policy and exact input must agree."""
    from rag_chunking import embedding_text
    if not path.is_file():
        return {}
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous["fingerprint"] != fingerprint(config, previous["source_digest"]):
            return {}
        validate_rows(previous["chunks"])
        return {digest(embedding_text(row)): row["vector"] for row in previous["chunks"]}
    except (KeyError, TypeError, ValueError, OSError):
        return {}
