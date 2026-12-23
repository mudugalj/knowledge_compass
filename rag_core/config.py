"""Configuration shared by RAG frontends and source connectors."""

from dataclasses import dataclass, field
from pathlib import Path
from .local_models import configured


@dataclass(frozen=True)
class RAGConfig:
    source_path: Path
    connector: str = "pdf_images"
    chunking_strategy: str = "fixed+metadata"
    embedding_model: str = field(default_factory=lambda: configured(True))
    answer_model: str = field(default_factory=lambda: configured(False))
    chunk_chars: int = 1400
    overlap_chars: int = 250
    top_k: int = 5
    rag_version: int = 20
    cache_dir: Path | None = None
    vector_backend: str = "memory"
    think: bool | None = None
    metadata: str = ""  # JSON of document fields the user corrected: title, doc_type, period
