"""Every retrieval technique as a switch, so a run or an experiment can turn one on or off.

The defaults reproduce the app's behaviour exactly. Code reads `current()`; an experiment wraps its calls in
`using(Settings(lexical=0))`. Environment variables still set the defaults (RAG_W_LEXICAL and friends).
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, fields, replace
import os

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
    # Scoring fixes (docs/RARITY_WEIGHTING.md). Measured one at a time before they become defaults.
    acronym_idf: bool = False                                          # weigh each acronym by how rare it is
    keep_codes: bool = False                                           # B2_2_I stays one token for BM25
    bm25_scope: str = "file"                                           # judge word rarity per file or over the dataset
    synonyms: bool = False                                             # use the dataset's synonym groups (MAS = the Authority)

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
    """The defaults with the matching profile in retrieval_profiles.json applied (e.g. BM25 off for MAS610)."""
    from .corpus import profile
    return Settings.from_dict(profile(*names).get("settings") or {})


__all__ = ["BM25_SCOPE", "DECOMPOSE", "REWRITE", "Settings", "current", "explicit", "for_scope", "using"]
