"""Small orchestration layer that composes connectors, chunkers and models."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from .metadata import enrich_pages
from rag_chunking import chunk_page, context_text, embedding_text, version_for

from . import index_cache
from .evidence import budget, check_revision, pin, respond
from .index_cache import Status
from .config import RAGConfig
from .policy import require_source
from .retrieval.filters import Filters, select
from .vectors import BACKENDS, open_index
from .connectors import CONNECTORS, get_connector
from .connectors.capabilities import CSV, DATA, NATIVE, detect
from . import native
from .embeddings import get_embedder
from .generation import get_generator
from .retrieval import hybrid_search


class RAGPipeline:
    """Shared V20 pipeline. Frontends provide settings and render results."""

    def __init__(self, config: RAGConfig):
        version_for(config.chunking_strategy)
        if not 0 <= config.overlap_chars < config.chunk_chars:
            raise ValueError("Overlap must be nonnegative and smaller than the chunk size.")
        if config.connector in {"excel", "csv_small"} and config.source_path.is_file():
            config = replace(config, connector=detect(config.source_path)[0])
        self.config = config
        if config.vector_backend not in BACKENDS:
            raise ValueError(f"Unknown vector backend: {config.vector_backend}")
        self._loaded_key = None
        self._engine = None
        self.connector = get_connector(config.connector)
        self.source_path = config.source_path
        self.binding = self.connector.binding(self.source_path) if config.connector in DATA - CSV else None
        if config.connector in {"sqlite", "duckdb"} and not config.source_path.is_file():
            from .connectors.db_config import DatabaseConfig
            db_config = DatabaseConfig.from_env()
            configured = db_config.sqlite_path if config.connector == "sqlite" else db_config.duckdb_path
            if configured:
                self.source_path = configured
        if config.connector != "mysql":
            require_source(self.source_path)
        self.embedder = get_embedder("auto", config.embedding_model)
        self.generator = get_generator("auto", config.answer_model, config.think)
        self._records: list[dict] | None = None
        self._index_stats: dict = {}

    @property
    def chunking_version(self) -> str:
        return version_for(self.config.chunking_strategy)

    def _cache_path(self) -> Path:
        return index_cache.cache_path(self.config, self.source_path)

    def _compatible_pdf(self):
        """Fixed and semantic PDF chunks have identical embedding input with or without tags."""
        cfg = self.config
        if cfg.connector not in {"pdf_images", "pdf_text"} or cfg.chunking_strategy not in {
            "fixed+metadata", "semantic+metadata"
        }:
            return None
        base = replace(cfg, chunking_strategy=cfg.chunking_strategy.split("+")[0])
        return base if index_cache.cache_path(base, self.source_path).is_file() else None

    def inspect_index(self, summary_only=False) -> Status:
        """Check the source and saved file. Never embed or overwrite during inspection."""
        if self.config.connector in DATA:
            if not self.source_path.is_file():
                return Status.MISSING
            return Status.TABLE if self.binding else Status.LIVE
        if self.config.connector in NATIVE:
            return Status.LIVE
        path = self._cache_path()
        config = self.config
        if not path.is_file() and (base := self._compatible_pdf()):
            config = base
            path = index_cache.cache_path(base, self.source_path)
        if not path.is_file():
            self._clear()
            if config.connector != "mysql" and not self.source_path.is_file():
                return Status.MISSING
            return index_cache.missing_status(path)
        try:
            checksum = index_cache.source_digest(config, self.source_path)
        except FileNotFoundError:
            self._clear()
            return Status.MISSING
        stat = path.stat() if path.is_file() else None
        key = (checksum, path, stat.st_ino, stat.st_mtime_ns, stat.st_size) if stat else None
        if self._records and key and key == self._loaded_key:
            return Status.READY
        self._clear()
        if summary_only and (stats := index_cache.summary(path, config, checksum)):
            self._index_stats = stats
            self._loaded_key = key
            return Status.READY
        status, saved = index_cache.read(path, config, checksum)
        if saved:
            self._records = saved["chunks"]
            for row in self._records:
                row["revision"] = checksum
            self._index_stats = saved["stats"]
            self._loaded_key = key
            if config != self.config:
                from rag_chunking.strategies.metadata import enrich
                for row in self._records:
                    enrich(row, row)
                    row.update(chunking_strategy=self.config.chunking_strategy,
                               chunking_version=self.chunking_version)
                self._index_stats["reused_vectors"] = True
        return status

    def _clear(self):
        self._records = self._engine = self._loaded_key = None
        self._index_stats = {}

    def load_cached_index(self) -> bool:
        return self.inspect_index() == Status.READY

    @property
    def records(self):
        if not self._records:
            raise ValueError("Load a current index before searching.")
        return self._records

    @property
    def snapshot(self):
        """Include the saved file revision so explicit rewrites refresh vector search."""
        return str(self._loaded_key)

    @property
    def vectors_loaded(self):
        return self._engine is not None

    def load_vectors(self, pool=None, checkpoint=None):
        """Warm the chosen backend, reusing only this exact snapshot in the session."""
        key = (self.config.vector_backend, self.snapshot)
        if pool is not None and key in pool:
            self._engine = pool[key]
        if self._engine is None:
            self._engine = open_index(self.config.vector_backend, self.records,
                                      self._cache_path().parent, self.snapshot, checkpoint, self._loaded_key[1])
        if pool is not None:
            pool[key] = self._engine

    def search(self, question, vector, rows, limit):
        self.load_vectors()
        return pin(hybrid_search(question, rows, vector, limit, self._engine), self._loaded_key[0])

    def index(self, progress=None, rebuild: bool = False, stage=None, checkpoint=None) -> list[dict]:
        """Return a cached index or build it once; optionally force rebuilding."""
        if self.config.connector in DATA:
            return []

        if self.config.connector in NATIVE:
            revision = index_cache.source_digest(self.config, self.source_path)
            self._records = native.records(self.source_path, self.config.connector, revision)
            return self._records

        def check():
            if checkpoint:
                checkpoint()

        vectors = {}
        model_revision = index_cache.embedding_identity(self.config.embedding_model)

        def embed(text):
            check()
            key = index_cache.digest(text)
            if key not in vectors:
                vectors[key] = self.embedder.embed(text)
            return vectors[key]

        check()
        if not rebuild and self.load_cached_index():
            return self._records
        self._clear()
        checksum = index_cache.source_digest(self.config, self.source_path)

        # Reuse only unchanged embedding inputs under the same encoder and chunk settings.
        if not rebuild:
            vectors.update(index_cache.reusable_vectors(self._cache_path(), self.config))
        if stage:
            stage("Reading source records…")
        records: list[dict] = []
        from .connectors.capabilities import check_size
        check_size(self.source_path, self.config.connector)
        source_records = self.connector.read_pages(self.source_path)
        enrich_pages(self.source_path, source_records, self.config.connector,
                     json.loads(self.config.metadata) if self.config.metadata else None)
        if stage:
            stage(f"Read {len(source_records):,} source records. Preparing chunks…")
        for source_no, page in enumerate(source_records, start=1):
            check()
            if stage and (source_no == 1 or source_no % 25 == 0 or source_no == len(source_records)):
                stage(f"Chunking source record {source_no:,} of {len(source_records):,}…")
            if stage and self.config.chunking_strategy.split("+", 1)[0] == "semantic":
                stage(f"Finding semantic boundaries in source record {source_no:,}…")
            page.setdefault("source_type", self.config.connector)
            page_records = chunk_page(
                page["text"], page["page"], self.config.chunking_strategy,
                self.config.chunk_chars, self.config.overlap_chars,
                semantic_embed=embed, source_record=page,
            )
            for record in page_records:
                fields = page.get("fields", {})
                if "native_path" in fields:
                    record["native_locator"] = fields["native_path"]
                elif "line_range" in fields:
                    record["native_locator"] = f"Lines {fields['line_range']}"
                elif "worksheet" in fields:
                    import re
                    refs = [int(n) for n in re.findall(r"\brow (\d+):", record["text"])]
                    if refs:
                        record["native_locator"] = f"{fields['worksheet']}!A{min(refs)}:{fields['last_column']}{max(refs)}"
                record["revision"] = checksum
                record["source"] = str(self.source_path)
                record["location"] = page.get("location", f"page={page['page']}")
                record["source_type"] = page.get("source_type", self.config.connector)
            records.extend(page_records)
        if not records:
            raise ValueError(f"{self.source_path.name} has no extractable text or records. Scanned PDFs need OCR first.")
        total = len(records)
        if stage:
            stage(f"Prepared {total:,} chunks. Creating embeddings…")
        for i, record in enumerate(records, start=1):
            record["vector"] = embed(embedding_text(record))
            if progress:
                progress(i, total)
        stats = {
            "source_record_count": len(source_records),
            "chunk_count": len(records),
            "embedding_dimension": len(records[0].get("vector", [])) if records else None,
        }
        check()
        if model_revision != index_cache.embedding_identity(self.config.embedding_model):
            raise RuntimeError("The embedding model changed during indexing. Retry with one revision.")
        if checksum != index_cache.source_digest(self.config, self.source_path):
            raise RuntimeError("Source changed during indexing. Please rebuild.")
        path = self._cache_path()
        index_cache.save(path, self.config, checksum, records, stats, checkpoint)
        stat = path.stat()
        self._loaded_key = (checksum, path, stat.st_ino, stat.st_mtime_ns, stat.st_size)
        self._records = records
        self._index_stats = stats
        return records

    def set_metadata(self, enabled: bool):
        """Clear or restore filter fields, preserving text, citations and existing vectors."""
        if not self.config.chunking_strategy.endswith("+metadata") or not self.load_cached_index():
            raise ValueError("Choose a ready metadata index.")
        from rag_chunking.strategies.metadata import enrich
        checksum = self._loaded_key[0]
        rows = [dict(row, metadata={}) for row in self.records]
        if enabled:
            pages = {p["page"]: p for p in self.connector.read_pages(self.source_path)}
            for row in rows:
                page = pages[row["page"]]
                page.setdefault("source_type", self.config.connector)
                enrich(row, page)
        if index_cache.source_digest(self.config, self.source_path) != checksum:
            raise ValueError("The source changed. Refresh its index first.")
        stats = dict(self.index_stats, metadata_cleared=not enabled)
        index_cache.save(self._cache_path(), self.config, checksum, rows, stats)
        self._clear()

    @property
    def index_stats(self) -> dict:
        """Summary of the currently loaded or most recently built index."""
        return dict(self._index_stats)

    def retrieve(self, question: str, limit=None, filters: Filters | None = None, csv_query=None) -> list[dict]:
        filters = filters or Filters()
        if self.config.connector in DATA:
            from .csv_evidence import table_evidence
            from .tables.bulk import expand_tables
            label = self.source_path.name
            tables = [{"label": label, "path": str(self.source_path), "connector": self.config.connector}]
            if self.binding:
                tables[0]["binding"] = self.binding
            tables = expand_tables(tables)
            if csv_query and len(tables) > 1:
                raise ValueError("Choose the worksheet by asking for its table name without RAG_CSV_QUERY.")
            plans = {label: csv_query} if csv_query else None
            return table_evidence(tables, question, [], plans, filters, limit or self.config.top_k)
        rows = self.index()
        if self.config.connector in NATIVE:
            eligible = select(rows, self.source_path.name, filters)
            return native.search(question, eligible, rows[0]["revision"], limit or self.config.top_k) if rows else []
        topic = self.embedder.embed(filters.topic) if filters.topic.strip() else None
        eligible = select(rows, self.source_path.name, filters, topic)
        if not eligible:
            return []
        count = limit or self.config.top_k
        return budget(self.search(question, self.embedder.embed(question), eligible, count), count)

    def prepare_evidence(self, evidence: list[dict], include_images: bool | None = None) -> dict:
        if not evidence:
            raise ValueError("No passages match these filters.")
        use_images = self.config.connector == "pdf_images" if include_images is None else include_images
        if self.config.connector not in DATA:
            check_revision(self, evidence)
        pages = list(dict.fromkeys(item["page"] for item in evidence))
        complete = list(dict.fromkeys(r["page"] for r in evidence if not r.get("partial_page")))
        page_images = self.connector.render_pages(self.source_path, complete[:3]) if use_images else []
        if use_images:
            check_revision(self, evidence)
        return {
            "context": "\n\n".join(context_text(item) for item in evidence),
            "pages": pages,
            "page_images": page_images,
        }

    def answer(self, question: str, evidence: list[dict], include_images: bool | None = None, profile="document") -> dict:
        prepared = self.prepare_evidence(evidence, include_images if profile == "document" else False)
        answer = respond(self.generator, question, evidence, prepared["context"], prepared["page_images"], profile)
        return {**prepared, **answer}

    def run(self, question: str, include_images: bool | None = None, limit: int | None = None, filters=None) -> dict:
        evidence = self.retrieve(question, limit, filters)
        return {**self.answer(question, evidence, include_images), "evidence": evidence}


def connector_labels() -> dict[str, str]:
    return {key: value[0] for key, value in CONNECTORS.items()}
