"""Existing UI and notebook imports use the same collection service as the CLI."""
from rag_core.collection import RAGCollection, discover_sources, _connector_for
from rag_core.connectors.capabilities import CSV_LARGE_THRESHOLD

__all__ = ["RAGCollection", "discover_sources", "_connector_for", "CSV_LARGE_THRESHOLD"]
