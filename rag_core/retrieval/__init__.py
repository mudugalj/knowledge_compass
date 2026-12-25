"""Retrieval shared by both frontends: dense cosine + BM25 + exact acronyms, optional rerank.

Scores stay on an absolute 0..~2 scale so results from different sources can be merged.
Rank-only fusion (RRF) would give every source's top hit the same score, which breaks that.
"""

import math
import re
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar

import numpy as np

from rag_chunking import embedding_text
from .. import tracing
from ..metadata import metadata_bonus, question_hints
from . import settings as retrieval_settings
from .corpus import CorpusStats, expand_acronyms, has_phrase, tokenize

STOP_WORDS = {
    "a", "an", "and", "are", "as", "be", "both", "by", "does", "for",
    "from", "has", "how", "if", "in", "is", "it", "of", "on", "or",
    "person", "the", "their", "there", "this", "to", "was", "what", "when",
}

# Fusion weights live in retrieval/settings.py (one switch per technique). These names stay for reference.
W_LEXICAL = retrieval_settings.Settings().lexical
W_ACRONYM = retrieval_settings.Settings().acronym
BM25_K1, BM25_B, BM25_SATURATION = 1.5, 0.75, 4.0
RERANK_POOL = 20


def tokens(text: str, keep_codes: bool = False) -> list[str]:
    return tokenize(text, keep_codes)


class ScoringContext:
    """Whole-dataset statistics for one collection, built lazily per tokenizer mode, plus its synonym groups."""

    def __init__(self, texts: list[str], groups=()):
        self.texts = texts
        self.groups = [list(g) for g in groups]
        self._stats: dict[bool, CorpusStats] = {}

    def stats(self, keep_codes: bool = False) -> CorpusStats:
        if keep_codes not in self._stats:
            phrases = [term for group in self.groups for term in group]
            self._stats[keep_codes] = CorpusStats.build(self.texts, keep_codes, phrases)
        return self._stats[keep_codes]

    def group_df(self, variants: list[str], keep_codes: bool = False) -> int:
        """Passages containing the term or any synonym (an upper bound: the largest single count)."""
        stats = self.stats(keep_codes)
        counts = [stats.phrases.get(v, stats.df.get(v, 0)) for v in variants]
        return max(counts, default=0)


_scoring: ContextVar[ScoringContext | None] = ContextVar("rag_scoring", default=None)


@contextmanager
def scoring_context(context: ScoringContext | None):
    token = _scoring.set(context)
    try:
        yield context
    finally:
        _scoring.reset(token)


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise ValueError("Embedding dimensions differ. Rebuild the index with the selected model.")
    x, y = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    nx, ny = np.linalg.norm(x), np.linalg.norm(y)
    return float(x @ y / (nx * ny)) if nx and ny else 0.0


def bm25(query_terms: set[str], documents: list[list[str]], stats: CorpusStats | None = None) -> list[float]:
    """Okapi BM25 over whole words, squashed to 0..1 so it can be added to a cosine score.

    With `stats`, word rarity and average length come from the whole dataset; without, from `documents` only."""
    if not documents or not query_terms:
        return [0.0] * len(documents)
    if stats is not None and stats.n:
        n, average, frequency = stats.n, stats.average_length or 1, stats.df
    else:
        n = len(documents)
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


W_METADATA = retrieval_settings.Settings().metadata  # period and document-type agreement


def hybrid_search(question: str, records: list[dict], query_vector: list[float], limit: int,
                  vector_index=None, reranker=None) -> list[dict]:
    """Score = dense + w·BM25 + w·acronym + w·metadata, each switchable in retrieval settings."""
    config = retrieval_settings.current()
    context = _scoring.get()
    keep = config.keep_codes
    terms = {t for t in tokens(question, keep) if t not in STOP_WORDS and len(t) > 1}
    acronyms = {t.lower() for t in re.findall(r"\b[A-Z]{2,}\b", question)}
    groups = context.groups if (context and config.synonyms) else []
    variants = expand_acronyms(acronyms, groups)
    if groups:  # a synonym named in the question brings its partners' words into the word match
        lowered = question.lower()
        for group in groups:
            if any(has_phrase(lowered, term.lower()) for term in group):
                terms |= {t for term in group for t in tokens(term, keep) if t not in STOP_WORDS and len(t) > 1}
    hints = question_hints(question)
    similarities = vector_index.search(query_vector, records, limit) if vector_index else {}
    if hasattr(vector_index, "candidates"):
        records = vector_index.candidates(records, terms | acronyms, similarities, limit)
    texts = [embedding_text(record) for record in records]
    words = [tokens(text, keep) for text in texts]
    dataset = context.stats(keep) if context and config.bm25_scope == "dataset" else None
    lexical = bm25(terms, words, dataset)
    # Rarity of each question acronym: over the dataset when known, else over these passages.
    weights = {a: 1.0 for a in acronyms}
    if config.acronym_idf and acronyms:
        if context:
            stats = context.stats(keep)
            weights = {a: stats.rarity(context.group_df(v, keep)) for a, v in variants.items()}
        else:
            local = CorpusStats.build(texts, keep, [x for v in variants.values() for x in v])
            weights = {a: local.rarity(max(local.phrases.get(x, local.df.get(x, 0)) for x in v))
                       for a, v in variants.items()}
    ranked = []
    for record, text, doc, lex in zip(records, texts, words, lexical):
        present = set(doc)
        lowered = text.lower() if groups else ""
        found = {a for a, v in variants.items()
                 if a in present or (groups and any(has_phrase(lowered, x) for x in v[1:]))}
        acronym = sum(weights[a] for a in found) / max(len(acronyms), 1)
        semantic = similarities.get(record["chunk_id"])
        if semantic is None:
            # A literal hit (especially an acronym) can outrank Chroma's nearest neighbors.
            if vector_index and not lex and not acronym:
                continue
            semantic = cosine(query_vector, record["vector"])
        bonus, why = metadata_bonus(hints, record.get("metadata"))
        ranked.append({**record, "semantic": semantic, "lexical": lex, "acronym": acronym, "metadata_match": why,
                       "score": (semantic if config.dense else 0.0) + config.lexical * lex
                       + config.acronym * acronym + config.metadata * bonus})
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return rerank_rows(question, ranked, reranker)[:limit]


def rerank_rows(question, ranked, reranker=None):
    """Optionally reorder the best candidates with a cross-encoder (see rag_core/retrieval/rerank.py)."""
    reranker = reranker or default_reranker()
    if not reranker or len(ranked) < 2:
        return ranked
    head, tail = ranked[:RERANK_POOL], ranked[RERANK_POOL:]
    with tracing.span("rerank", "model", model=retrieval_settings.current().rerank, pool=len(head)):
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
    if path := retrieval_settings.current().rerank:
        from .rerank import load
        return load(path)
    return None
