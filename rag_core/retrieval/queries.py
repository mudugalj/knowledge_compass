"""Turn one question into the search queries to run: the question itself, plus sub-questions or rewrites.

Off by default. The question as asked is always the first query, so turning these on can add passages but never
removes what the plain search found before diversity is applied.

- decompose="rules": split at "?", ";" and "and" + a new question word. No model.
- decompose="llm":   the model splits it into at most three standalone sub-questions.
- rewrite="llm":     the model writes a keyword query (synonyms, codes, document words).
- rewrite="hyde":    the model writes a short passage that would answer it; that passage is searched.
"""

from __future__ import annotations

import re

from .. import tracing
from .settings import Settings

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
        "Write one search query for a regulatory reporting document library: 5 to 12 keywords, including likely "
        "synonyms and the exact codes in the question. One line, nothing else.\n\n"
        f"Question: {question}")
    return _lines(reply)[:1]


def rewrite_hyde(question: str, complete) -> list[str]:
    reply = complete(
        "Write two or three sentences that could appear in a regulatory notice, FAQ or guideline and would answer "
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


__all__ = ["decompose_llm", "decompose_rules", "expand", "rewrite_hyde", "rewrite_llm"]
