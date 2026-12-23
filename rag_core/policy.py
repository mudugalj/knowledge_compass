"""Local preview capabilities. These switches provide no multi-user identity boundary."""

import os
from pathlib import Path


def enabled(name):
    return os.getenv(name, "").lower().strip() in {"true", "yes", "1"}


def roots():
    return [Path(p).expanduser().resolve() for p in os.getenv("RAG_SOURCE_ROOTS", "").split(os.pathsep) if p]


def permitted(path):
    allowed = roots()
    return not allowed or any(Path(path).resolve().is_relative_to(root) for root in allowed)


def require_source(path):
    if not permitted(path):
        raise ValueError("Choose a source inside the configured RAG_SOURCE_ROOTS.")


def diagnostics(record):
    """Store counters and model choices only unless local evidence retention is enabled."""
    if enabled("RAG_KEEP_EVIDENCE"):
        return record
    keep = ("timestamp_utc", "rag_version", "revision", "profile", "status", "inference",
            "chunking_strategy", "vector_backend", "embedding_model", "answer_model", "think")
    return {**{key: record[key] for key in keep if key in record},
            "evidence_count": len(record.get("evidence", [])),
            "unmatched_count": len(record.get("citations_not_retrieved", []))}
