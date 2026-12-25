"""Dataset-wide word statistics, the code-aware tokenizer, synonym groups and per-dataset retrieval profiles.

Why this exists (docs/RARITY_WEIGHTING.md has worked examples):
- Rarity: a word or code found in many passages says little about which passage answers. BM25 already weighs words
  by rarity (IDF); the acronym bonus did not, so "MAS", in hundreds of passages, counted as much as "SSIC".
- Scope: rarity must be judged over the whole dataset. Judged inside each file, the 5-passage Notice and the
  422-passage Banking Act each had their own idea of "rare", and their scores were then compared as equals.
- Codes: MAS codes such as B2_2_I must stay one token. Split into b2 / 2 / i they become the commonest tokens.
- Synonyms: the Banking Act never writes "MAS"; it writes "the Authority". A synonym group lets both match.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ROOT / "retrieval_profiles.json"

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


# ---- per-dataset profiles ----------------------------------------------------------------------------------------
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


__all__ = ["CODE", "CorpusStats", "expand_acronyms", "has_phrase", "idf", "profile", "synonym_groups", "tokenize"]
