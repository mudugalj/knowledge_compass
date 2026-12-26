"""Find passages: dense cosine + BM25 + exact acronyms + metadata, optional rerank. Every technique is a switch.

Scores stay on an absolute 0..~2 scale so results from different files can be merged.
Settings come from, in order: the caller, the project's entry in profiles.json, the defaults below.
"""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, fields, replace
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re

import numpy as np

from . import tracing
from .chunking import embedding_text
from .config import ROOT
from .metadata import metadata_bonus, question_hints

# ---- settings -----------------------------------------------------------------------------------------------------
RERANKER = str(ROOT / ".models" / "bge-reranker-base") if (ROOT / ".models" / "bge-reranker-base").is_dir() \
    else "BAAI/bge-reranker-base"


DECOMPOSE = ("off", "rules", "llm")
REWRITE = ("off", "llm", "hyde")
BM25_SCOPE = ("file", "dataset")


@dataclass(frozen=True)
class Settings:
    dense: bool = True                                                 # cosine similarity, weight 1
    lexical: float = float(os.getenv("RAG_W_LEXICAL", 0.35))         # BM25 word match
    acronym: float = float(os.getenv("RAG_W_ACRONYM", 0.75))         # upper-case codes found in the chunk
    metadata: float = float(os.getenv("RAG_W_METADATA", 0.8))        # period and document type agree
    rerank: str = os.getenv("RAG_RERANKER", "")                       # cross-encoder id or folder; empty = off
    diversify: bool = True                                             # no file fills more than half the results
    supersede: bool = True                                             # drop narrated rows a full SQL result replaces
    decompose: str = "off"                                             # split a many-part question into sub-queries
    rewrite: str = "off"                                               # add a model-written query (keywords or HyDE)
    acronym_idf: bool = False                                          # weigh each acronym by how rare it is
    keep_codes: bool = False                                           # B2_2_I stays one token for BM25
    bm25_scope: str = "file"                                           # judge word rarity per file or over the dataset
    synonyms: bool = False                                             # use the dataset's synonym groups

    def __post_init__(self):
        if self.decompose not in DECOMPOSE:
            raise ValueError(f"decompose must be one of {', '.join(DECOMPOSE)}.")
        if self.rewrite not in REWRITE:
            raise ValueError(f"rewrite must be one of {', '.join(REWRITE)}.")
        if self.bm25_scope not in BM25_SCOPE:
            raise ValueError(f"bm25_scope must be one of {', '.join(BM25_SCOPE)}.")
        for name in ("lexical", "acronym", "metadata"):
            if not 0 <= getattr(self, name) <= 5:
                raise ValueError(f"{name} weight must be between 0 and 5.")

    def label(self) -> str:
        """Short name of what differs from the defaults, e.g. 'lexical=0 · rerank'."""
        base, parts = Settings(), []
        for f in fields(self):
            value, default = getattr(self, f.name), getattr(base, f.name)
            if value == default:
                continue
            if isinstance(value, bool):
                parts.append(("+" if value else "no ") + f.name)
            elif f.name == "rerank":
                parts.append("rerank" if value else "no rerank")
            else:
                parts.append(f"{f.name}={value:g}" if isinstance(value, float) else f"{f.name}={value}")
        return " · ".join(parts) or "baseline"

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, values: dict | None) -> "Settings":
        known = {f.name for f in fields(cls)}
        return replace(cls(), **{k: v for k, v in (values or {}).items() if k in known})

    @property
    def uses_model(self) -> bool:
        return self.decompose == "llm" or self.rewrite != "off"


_current: ContextVar[Settings | None] = ContextVar("rag_retrieval_settings", default=None)


def current() -> Settings:
    return _current.get() or Settings()


@contextmanager
def using(settings: Settings | dict | None):
    value = settings if isinstance(settings, Settings) else Settings.from_dict(settings)
    token = _current.set(value)
    try:
        yield value
    finally:
        _current.reset(token)


def explicit() -> Settings | None:
    """Settings a caller chose for this run or experiment; None means use the dataset's profile."""
    return _current.get()


def for_scope(*names: str) -> Settings:
    """The defaults with the matching profile in profiles.json applied."""
    return Settings.from_dict(profile(*names).get("settings") or {})


# ---- words, rarity and per-project profiles --------------------------------------------------------------------------


PROFILES = Path(__file__).parent / "profiles.json"
CODE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+")  # B2_2_I, BU_0003, Bk_Number
WORD = re.compile(r"[a-z0-9]+")


def tokenize(text: str, keep_codes: bool = False) -> list[str]:
    """Lower-case words and digits. With keep_codes, B2_2_I stays one token instead of b2, 2, i."""
    if not keep_codes:
        return WORD.findall(text.lower())
    out = []
    position = 0
    for match in CODE.finditer(text):
        out += WORD.findall(text[position:match.start()].lower())
        out.append(match[0].lower())
        position = match.end()
    return out + WORD.findall(text[position:].lower())


def idf(n: int, df: int) -> float:
    """BM25's rarity weight: high for a term in few passages, near zero for one in almost all."""
    return math.log(1 + (n - df + 0.5) / (df + 0.5))


@dataclass
class CorpusStats:
    """How many passages contain each token, over every passage of the dataset."""
    n: int = 0
    df: Counter = field(default_factory=Counter)
    total_length: int = 0
    phrases: dict = field(default_factory=dict)  # lower-case phrase -> number of passages containing it

    @classmethod
    def build(cls, texts, keep_codes: bool = False, phrases=()) -> "CorpusStats":
        stats = cls()
        wanted = {p.lower() for p in phrases}
        counts = Counter()
        for text in texts:
            words = tokenize(text, keep_codes)
            stats.n += 1
            stats.total_length += len(words)
            stats.df.update(set(words))
            lowered = text.lower()
            counts.update(p for p in wanted if has_phrase(lowered, p))
        stats.phrases = dict(counts)
        return stats

    @property
    def average_length(self) -> float:
        return self.total_length / self.n if self.n else 1.0

    def idf(self, token: str) -> float:
        return idf(self.n, self.df.get(token, 0))

    def rarity(self, df: int) -> float:
        """0..1: 1 for a term in one passage, falling towards 0 as it appears in more."""
        top = idf(self.n, 1)
        return min(1.0, idf(self.n, df) / top) if self.n and top > 0 else 1.0


def has_phrase(lowered_text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", lowered_text) is not None


def _profiles() -> dict:
    try:
        data = json.loads(PROFILES.read_text(encoding="utf-8"))
        return {str(k).casefold(): v for k, v in data.items() if not str(k).startswith("_")}
    except (OSError, ValueError, AttributeError):
        return {}


def profile(*names: str) -> dict:
    """The first profile matching a scope name (workspace or dataset), compared case-insensitively."""
    found = _profiles()
    for name in names:
        if name and str(name).removeprefix("Workspace · ").casefold() in found:
            return found[str(name).removeprefix("Workspace · ").casefold()]
    return {}


def synonym_groups(*names: str) -> list[list[str]]:
    groups = profile(*names).get("synonyms") or []
    return [[str(term) for term in group if str(term).strip()] for group in groups if len(group) > 1]


def expand_acronyms(acronyms: set[str], groups: list[list[str]]) -> dict[str, list[str]]:
    """Each question acronym with the phrases that count as the same thing (itself first)."""
    out = {}
    for acronym in acronyms:
        variants = [acronym]
        for group in groups:
            if acronym in {term.lower() for term in group}:
                variants += [term.lower() for term in group if term.lower() != acronym]
        out[acronym] = list(dict.fromkeys(variants))
    return out


# ---- extra queries (off by default) ----------------------------------------------------------------------------------


MAX_QUERIES = 4
MIN_WORDS = 3
STARTERS = r"(?:what|which|how|when|where|who|why|is|are|does|do|can|list|show|give|explain|describe)"
SPLIT = re.compile(rf"\?\s+|;\s+|,?\s+and\s+(?:also\s+)?(?={STARTERS}\b)|\s+also\s+(?={STARTERS}\b)", re.I)


def _words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9_]+", text))


def decompose_rules(question: str) -> list[str]:
    """Sub-questions found by punctuation and joining words. One part means nothing to split."""
    parts = [p.strip(" ,.?") for p in SPLIT.split(question.strip())]
    parts = [p for p in parts if _words(p) >= MIN_WORDS]
    return parts if len(parts) > 1 else []


def _lines(reply: str) -> list[str]:
    out = []
    for line in reply.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)]|Q\d*:)\s*", "", line).strip().strip('"')
        if _words(line) >= MIN_WORDS and line not in out:
            out.append(line)
    return out


def decompose_llm(question: str, complete) -> list[str]:
    reply = complete(
        "Split the question into the smallest set of standalone sub-questions needed to answer it, at most 3, "
        "one per line, nothing else. Keep every code, report name and number exactly. "
        f"If it asks only one thing, write it unchanged.\n\nQuestion: {question}")
    parts = _lines(reply)[:3]
    return parts if len(parts) > 1 else []


def rewrite_llm(question: str, complete) -> list[str]:
    reply = complete(
        "Write one search query for a document library: 5 to 12 keywords, including likely "
        "synonyms and the exact codes in the question. One line, nothing else.\n\n"
        f"Question: {question}")
    return _lines(reply)[:1]


def rewrite_hyde(question: str, complete) -> list[str]:
    reply = complete(
        "Write two or three sentences that could appear in the documents and would answer "
        "the question. Do not say you are unsure. Plain text only.\n\n"
        f"Question: {question}")
    text = " ".join(reply.split())
    return [text] if _words(text) >= MIN_WORDS else []


def expand(question: str, config: Settings, complete=None) -> list[str]:
    """The queries to search, the original first. A model step that fails is recorded and skipped."""
    queries = [question]
    if config.decompose != "off":
        with tracing.span("query.decompose", "model" if config.decompose == "llm" else "stage",
                          method=config.decompose) as step:
            if config.decompose == "rules":
                parts = decompose_rules(question)
            elif complete:
                parts = _safe(decompose_llm, question, complete, step)
            else:
                parts = []
                step.set(skipped=True, reason="no model that can write text")
            step.set(queries=parts)
            queries += parts
    if config.rewrite != "off":
        with tracing.span("query.rewrite", "model", method=config.rewrite) as step:
            if complete:
                parts = _safe(rewrite_hyde if config.rewrite == "hyde" else rewrite_llm, question, complete, step)
            else:
                parts = []
                step.set(skipped=True, reason="no model that can write text")
            step.set(queries=parts)
            queries += parts
    return list(dict.fromkeys(q for q in queries if q.strip()))[:MAX_QUERIES]


def _safe(func, question, complete, step):
    try:
        return func(question, complete)
    except Exception as exc:  # a failed rewrite must never cost the plain search
        step.set(failed=f"{type(exc).__name__}: {exc}"[:200], skipped=True)
        return []


# ---- scoring ---------------------------------------------------------------------------------------------------------


STOP_WORDS = {
    "a", "an", "and", "are", "as", "be", "both", "by", "does", "for",
    "from", "has", "how", "if", "in", "is", "it", "of", "on", "or",
    "person", "the", "their", "there", "this", "to", "was", "what", "when",
}
BM25_K1, BM25_B, BM25_SATURATION = 1.5, 0.75, 4.0
RERANK_POOL = 20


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


def hybrid_search(question: str, records: list[dict], query_vector: list[float], limit: int,
                  vectors=None, reranker=None) -> list[dict]:
    """Score = dense + w·BM25 + w·acronym + w·metadata, each switchable in retrieval settings."""
    config = current()
    context = _scoring.get()
    keep = config.keep_codes
    terms = {t for t in tokenize(question, keep) if t not in STOP_WORDS and len(t) > 1}
    acronyms = {t.lower() for t in re.findall(r"\b[A-Z]{2,}\b", question)}
    groups = context.groups if (context and config.synonyms) else []
    variants = expand_acronyms(acronyms, groups)
    if groups:  # a synonym named in the question brings its partners' words into the word match
        lowered = question.lower()
        for group in groups:
            if any(has_phrase(lowered, term.lower()) for term in group):
                terms |= {t for term in group for t in tokenize(term, keep) if t not in STOP_WORDS and len(t) > 1}
    hints = question_hints(question)
    similarities = vectors.search(query_vector) if vectors else {}
    texts = [embedding_text(record) for record in records]
    words = [tokenize(text, keep) for text in texts]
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
            semantic = cosine(query_vector, record["vector"])
        bonus, why = metadata_bonus(hints, record.get("metadata"))
        ranked.append({**record, "semantic": semantic, "lexical": lex, "acronym": acronym, "metadata_match": why,
                       "score": (semantic if config.dense else 0.0) + config.lexical * lex
                       + config.acronym * acronym + config.metadata * bonus})
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return rerank_rows(question, ranked, reranker)[:limit]


def rerank_rows(question, ranked, reranker=None):
    """Optionally reorder the best candidates with a cross-encoder."""
    reranker = reranker or load_reranker(current().rerank)
    if not reranker or len(ranked) < 2:
        return ranked
    head, tail = ranked[:RERANK_POOL], ranked[RERANK_POOL:]
    with tracing.span("rerank", "model", model=current().rerank, pool=len(head)):
        scores = reranker(question, [embedding_text(r) for r in head])
    for row, value in zip(head, scores):
        row["rerank"] = float(value)
    # Keep the final score above the unreranked tail so merged results stay ordered.
    top = max((r["score"] for r in head), default=0) + 1
    order = sorted(head, key=lambda r: r["rerank"], reverse=True)
    for position, row in enumerate(order):
        row["score"] = top - position * 1e-3
    return order + tail


@lru_cache(maxsize=1)
def load_reranker(path: str):
    """A local cross-encoder, or None when reranking is off. Needs `pip install sentence-transformers`."""
    if not path:
        return None
    try:
        from sentence_transformers import CrossEncoder
    except ImportError as exc:
        raise RuntimeError("Install sentence-transformers to use the reranker.") from exc
    model = CrossEncoder(path)
    return lambda question, passages: model.predict([(question, p) for p in passages]).tolist()
