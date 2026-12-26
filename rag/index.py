"""One file's searchable index: read, chunk, embed, save as JSON, search. Unchanged files and passages are reused."""

from dataclasses import dataclass
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from .answer import pin
from .chunking import DEFAULT_STRATEGY, chunk_page, embedding_text, version_for
from .config import EMBEDDER, checksum, digest, index_dir, revision
from .metadata import enrich_pages
from .models import embed
from .readers import read_pages
from .retrieval import hybrid_search

RAG_VERSION, CHUNK_CHARS, OVERLAP_CHARS = 20, 1400, 250
# Bump a reader's version when what it emits changes, so saved indexes rebuild instead of serving old text.
READER_VERSIONS = {"table_text": ":location-v2:narrative-v2", "markdown": ":anchors-v3:location-v2:front-matter-v1"}


class Vectors:
    """Exact cosine search. Rows are normalized once, so a search is one matrix multiplication."""

    def __init__(self, rows: list[dict]):
        self.ids = [row["chunk_id"] for row in rows]
        self.matrix = np.array([row["vector"] for row in rows], dtype=np.float32)
        lengths = np.linalg.norm(self.matrix, axis=1, keepdims=True)
        self.matrix /= np.where(lengths == 0, 1, lengths)

    def search(self, vector) -> dict[str, float]:
        query = np.asarray(vector, dtype=np.float32)
        if query.size != self.matrix.shape[1]:
            raise ValueError("Embedding dimensions differ. Rebuild the project with the current embedding model.")
        return dict(zip(self.ids, (self.matrix @ (query / (np.linalg.norm(query) or 1))).tolist()))


def identity(model: str) -> str:
    try:
        return revision(model)
    except ValueError:
        return f"{model}:missing"


def file_version(path: Path) -> tuple:
    info = path.stat()
    return info.st_ino, info.st_size, info.st_mtime_ns


@dataclass
class Index:
    path: Path
    reader: str
    strategy: str = DEFAULT_STRATEGY
    model: str = EMBEDDER
    folder: Path | None = None

    def __post_init__(self):
        version_for(self.strategy)
        self.records: list[dict] = []
        self.snapshot: tuple = ()  # source checksum and saved file version of the loaded records
        self._vectors = None

    @property
    def file(self) -> Path:
        name = (f"rag_index_{digest(str(self.path))[:10]}_{self.reader}_{digest(identity(self.model))[:8]}_"
                f"{self.strategy}_{version_for(self.strategy)}.json")
        return (self.folder or index_dir()) / name

    def fingerprint(self, source: str) -> str:
        """Everything that decides the embedded text and its vectors. A different value means: rebuild."""
        extra = READER_VERSIONS.get(self.reader) or (":location-v2" if "+metadata" in self.strategy else "")
        return digest(f"V{RAG_VERSION}:{source}:{self.reader}:{self.strategy}:{version_for(self.strategy)}:"
                      f"{identity(self.model)}:{CHUNK_CHARS}:{OVERLAP_CHARS}{extra}")

    def load(self) -> bool:
        """True when a saved index matches the file as it is now."""
        try:
            source = checksum(self.path)
            key = (source, *file_version(self.file))
            if self.records and key == self.snapshot:
                return True
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            if saved["fingerprint"] != self.fingerprint(source):
                return False
            validate(saved["chunks"])
        except (OSError, ValueError, KeyError, TypeError):
            return False
        self._use(saved["chunks"], key)
        return True

    def _use(self, records: list[dict], key: tuple) -> None:
        for row in records:
            row["revision"] = key[0]
        self.records, self.snapshot, self._vectors = records, key, None

    def build(self, progress=None) -> list[dict]:
        """Return the saved index, or make it. `progress(done, total)` counts embedded passages."""
        if self.load():
            return self.records
        source, model = checksum(self.path), identity(self.model)
        vectors = self._reusable()

        def vector(text):
            key = digest(text)
            if key not in vectors:
                vectors[key] = embed(text, self.model)
            return vectors[key]

        pages = read_pages(self.path, self.reader)
        enrich_pages(self.path, pages, self.reader)
        records = []
        for page in pages:
            for record in chunk_page(page["text"], page["page"], self.strategy, CHUNK_CHARS, OVERLAP_CHARS, vector, page):
                record.update(revision=source, source=str(self.path), source_type=page["source_type"],
                              location=page.get("location", f"page={page['page']}"))
                records.append(record)
        for number, record in enumerate(records, 1):
            record["vector"] = vector(embedding_text(record))
            if progress:
                progress(number, len(records))
        if source != checksum(self.path) or model != identity(self.model):
            raise ValueError(f"{self.path.name} or the embedding model changed during the build. Build again.")
        self._save(source, records)
        self._use(records, (source, *file_version(self.file)))
        return records

    def _reusable(self) -> dict[str, list[float]]:
        """Vectors of the previous version of this file: only passages that changed are embedded again."""
        try:
            previous = json.loads(self.file.read_text(encoding="utf-8"))
            if previous["fingerprint"] == self.fingerprint(previous["source_digest"]):
                validate(previous["chunks"])
                return {digest(embedding_text(row)): row["vector"] for row in previous["chunks"]}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return {}

    def _save(self, source: str, records: list[dict]) -> None:
        validate(records)
        write_json(self.file, {"connector": self.reader, "chunking_strategy": self.strategy, "embedding_model": self.model,
                               "source_digest": source, "fingerprint": self.fingerprint(source), "chunks": records})

    def search(self, question: str, query_vector: list[float], limit: int) -> list[dict]:
        if self._vectors is None:
            self._vectors = Vectors(self.records)
        return pin(hybrid_search(question, self.records, query_vector, limit, self._vectors), self.snapshot[0])


def write_json(path: Path, data, indent=None) -> None:
    """Write then rename, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        try:
            json.dump(data, stream, ensure_ascii=False, indent=indent, default=str)
            stream.close()
            Path(stream.name).replace(path)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def validate(rows: list[dict]) -> None:
    """Refuse a damaged index before it is saved or used."""
    size, ids = len(rows[0]["vector"]) if rows else 0, set()
    for row in rows:
        if not size or len(row["vector"]) != size or not all(math.isfinite(v) for v in row["vector"]):
            raise ValueError("Invalid embedding.")
        if row["chunk_id"] in ids or not row["text"].strip():
            raise ValueError("Missing text or duplicate passage.")
        ids.add(row["chunk_id"])
    if not rows:
        raise ValueError("Empty index.")
