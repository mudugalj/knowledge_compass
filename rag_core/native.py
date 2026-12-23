"""Search code symbols, direct callers and database schema names without chunking or vectors."""

import re
from functools import lru_cache
from .connectors import get_connector
from .evidence import pin
from .retrieval import STOP_WORDS


@lru_cache(maxsize=128)
def records(path, kind, revision):
    output = []
    for page in get_connector(kind).read_pages(path):
        meta = page.get("fields", {})
        calls = meta.get("calls", [])
        text = page["text"][:6000] + ("\n[Excerpt truncated]" if len(page["text"]) > 6000 else "")
        if calls:
            text = f"{meta.get('qualified_name', 'Module')} calls {', '.join(calls)}\n{text}"
        output.append(dict(page, chunk=1, part=1, chunk_id=page["location"], text=text, metadata=meta,
                           heading_path=page.get("heading_path", []), source=str(path), source_type=kind,
                           source_connector=kind, revision=revision, native_locator=page["location"],
                           chunking_strategy="AST" if kind.endswith("_code") else "schema",
                           chunking_version="native-v1"))
    return output


def search(question, rows, revision, limit):
    words = set(re.findall(r"\w+", question.lower())) - STOP_WORDS - {"code", "function", "calls", "call", "which", "class"}
    incoming = bool(re.search(r"\b(callers?|calls?|invokes?|uses?)\s+\w+", question, re.I))
    ranked = []
    for row in rows:
        meta = row["metadata"]
        targets = {name.split(".")[-1].casefold() for name in meta.get("calls", [])}
        name = meta.get("qualified_name", "").split(".")[-1].casefold()
        matches = words & set(re.findall(r"\w+", (row["location"] + " " + row["text"]).lower()))
        if not matches:
            continue
        score = len(matches) / max(1, len(words)) + 2 * (name in words) + (4 if incoming else 1) * bool(targets & words)
        ranked.append(dict(row, semantic=0.0, lexical=score, acronym=0.0, score=score))
    return pin(sorted(ranked, key=lambda item: -item["score"])[:limit], revision)
