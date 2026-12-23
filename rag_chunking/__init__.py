"""On-demand chunking strategies shared by the CLI and Streamlit app.

Each strategy emits the same record shape. Embedding, retrieval and citations
stay in the RAG apps; this package only prepares source-aware chunk records.
"""

from .registry import STRATEGIES, get_strategy, chunk_page, version_for


def embedding_text(record: dict) -> str:
    """Text sent to the embedding model; metadata strategies may enrich it."""
    return record.get("embedding_text") or record["text"]


def context_text(record: dict) -> str:
    """Text passed to generation with the connector's source location."""
    location = record.get("location", f"page={record['page']}")
    child = f"[{location}] (passage {record.get('part', record.get('chunk', 1))})\n{record['text']}"
    parent = record.get("parent_text")
    if parent and parent.strip() and parent.strip() != record["text"].strip():
        return (f"[{location}] section context\n{parent}\n\n"+
                f"[Retrieved child passage]\n{child}")
    return child

__all__ = ["STRATEGIES", "get_strategy", "chunk_page", "version_for", "embedding_text", "context_text"]
