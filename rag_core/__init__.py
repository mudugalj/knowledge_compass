"""Shared RAG building blocks used by both the CLI and Streamlit UI."""

from .config import RAGConfig
from .pipeline import RAGPipeline

__all__ = ["RAGConfig", "RAGPipeline"]
