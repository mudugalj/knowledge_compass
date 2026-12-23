"""Retrieval shared by both frontends: dense cosine + BM25 + exact acronyms, optional rerank.

Scores stay on an absolute 0..~2 scale so results from different sources can be merged.
Rank-only fusion (RRF) would give every source's top hit the same score, which breaks that.
"""

import math
import os
import re
from collections import Counter

import numpy as np

from rag_chunking import embedding_text
from ..metadata import metadata_bonus, question_hints

STOP_WORDS = {
    "a", "an", "and", "are", "as", "be", "both", "by", "does", "for",
    "from", "has", "how", "if", "in", "is", "it", "of", "on", "or",
    "person", "the", "their", "there", "this", "to", "was", "what", "when",
}

# Fusion weights. Override with RAG_W_LEXICAL / RAG_W_ACRONYM to experiment, then run the benchmark.
W_LEXICAL = float(os.getenv("RAG_W_LEXICAL", 0.35))
W_ACRONYM = float(os.getenv("RAG_W_ACRONYM", 0.75))
BM25_K1, BM25_B, BM25_SATURATION = 1.5, 0.75, 4.0
RERANK_POOL = 20


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise ValueError("Embedding dimensions differ. Rebuild the index with the selected model.")
    x, y = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    nx, ny = np.linalg.norm(x), np.linalg.norm(y)
    return float(x @ y / (nx * ny)) if nx and ny else 0.0


def bm25(query_terms: set[str], documents: list[list[str]]) -> list[float]:
    """Okapi BM25 over whole words, squashed to 0..1 so it can be added to a cosine score."""
    n = len(documents)
    if not n or not query_terms:
        return [0.0] * n
    average = sum(map(len, documents)) / n or 1
    frequency = Counter(t for doc in documents for t in set(doc) & query_terms)
    scores = []
    for doc in documents:
        counts, length, total = Counter(doc), len(doc), 0.0
        for term in query_terms:
            tf = counts.get(term, 0)
            if tf:
                idf = math.log(1 + (n - frequency[term] + .5) / (frequency[term] + .5))
                total += idf * tf * (BM25_K1 + 1) / (tf + BM25_K1 * (1 - BM25_B + BM25_B * length / average))
        scores.append(total / (total + BM25_SATURATION))
    return scores


W_METADATA = float(os.getenv("RAG_W_METADATA", "0.8"))  # period and document-type agreement


def hybrid_search(question: str, records: list[dict], query_vector: list[float], limit: int,
                  vector_index=None, reranker=None) -> list[dict]:
    terms = {t for t in tokens(question) if t not in STOP_WORDS and len(t) > 1}
    acronyms = {t.lower() for t in re.findall(r"\b[A-Z]{2,}\b", question)}
    hints = question_hints(question)
    similarities = vector_index.search(query_vector, records, limit) if vector_index else {}
    if hasattr(vector_index, "candidates"):
        records = vector_index.candidates(records, terms | acronyms, similarities, limit)
    words = [tokens(embedding_text(record)) for record in records]
    lexical = bm25(terms, words)
    ranked = []
    for record, doc, lex in zip(records, words, lexical):
        present = set(doc)
        acronym = sum(a in present for a in acronyms) / max(len(acronyms), 1)
        semantic = similarities.get(record["chunk_id"])
        if semantic is None:
            # A literal hit (especially an acronym) can outrank Chroma's nearest neighbors.
            if vector_index and not lex and not acronym:
                continue
            semantic = cosine(query_vector, record["vector"])
        bonus, why = metadata_bonus(hints, record.get("metadata"))
        ranked.append({**record, "semantic": semantic, "lexical": lex, "acronym": acronym, "metadata_match": why,
                       "score": semantic + W_LEXICAL * lex + W_ACRONYM * acronym + W_METADATA * bonus})
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return rerank_rows(question, ranked, reranker)[:limit]


def rerank_rows(question, ranked, reranker=None):
    """Optionally reorder the best candidates with a cross-encoder (see rag_core/retrieval/rerank.py)."""
    reranker = reranker or default_reranker()
    if not reranker or len(ranked) < 2:
        return ranked
    head, tail = ranked[:RERANK_POOL], ranked[RERANK_POOL:]
    scores = reranker(question, [embedding_text(r) for r in head])
    for row, value in zip(head, scores):
        row["rerank"] = float(value)
    # Keep the final score above the unreranked tail so merged results stay ordered.
    top = max((r["score"] for r in head), default=0) + 1
    order = sorted(head, key=lambda r: r["rerank"], reverse=True)
    for position, row in enumerate(order):
        row["score"] = top - position * 1e-3
    return order + tail


def default_reranker():
    if path := os.getenv("RAG_RERANKER"):
        from .rerank import load
        return load(path)
    return None
