"""Lazy strategy registry. Only the selected chunker module is imported."""

from __future__ import annotations

from importlib import import_module

STRATEGIES = {
    "fixed": {
        "version": "CH0-fixed-v1",
        "label": "CH0 · Fixed character + overlap (current baseline)",
        "module": ".strategies.fixed",
    },
    "structure": {
        "version": "CH1-structure-v1",
        "label": "CH1 · Structure-aware PDF",
        "module": ".strategies.structure",
    },
    "hierarchical": {
        "version": "CH2-hierarchical-v1",
        "label": "CH2 · Structure + parent context",
        "module": ".strategies.hierarchical",
    },
    "metadata": {
        "version": "CH3-metadata-v2",
        "label": "CH3 · Metadata enrichment",
        "module": ".strategies.metadata",
    },
    "semantic": {
        "version": "CH4-semantic-v1",
        "label": "CH4 · Semantic sentence boundaries",
        "module": ".strategies.semantic",
    },
}


def version_for(name: str) -> str:
    """Return version for a single strategy or an ordered ``+`` composition."""
    parts = name.split("+")
    if parts[0] not in {"fixed", "structure", "hierarchical", "semantic"} or parts[1:] not in ([], ["metadata"]):
        raise ValueError("Choose one core strategy (fixed, structure, hierarchical, semantic) and optional +metadata.")
    return "+".join(STRATEGIES[part]["version"] for part in parts)


def get_strategy(name: str):
    """Load a single core chunker."""
    version_for(name)
    if "+" in name:
        raise ValueError("Use chunk_page for add-ons.")
    module = import_module(STRATEGIES[name]["module"], package=__package__)
    return module.chunk_page


def chunk_page(text: str, page_no: int, name: str, chunk_chars: int = 1400,
               overlap_chars: int = 250, semantic_embed=None, source_record=None) -> list[dict]:
    """Run one core strategy, then optional enrichments such as metadata."""
    version = version_for(name)
    parts = name.split("+")
    base = parts[0]
    if base == "semantic":
        if semantic_embed is None:
            raise ValueError("Semantic chunking requires the selected embedding model.")
        records = get_strategy(base)(text, page_no, chunk_chars, overlap_chars, semantic_embed)
    else:
        records = get_strategy(base)(text, page_no, chunk_chars, overlap_chars)
    if len(parts) == 2:
        from .strategies.metadata import enrich
        for record in records:
            enrich(record, source_record or {})
    for record in records:
        record["chunking_strategy"] = name
        record["chunking_version"] = version
    return records
