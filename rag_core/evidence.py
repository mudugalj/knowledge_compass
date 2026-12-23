"""Pin retrieved units, verify extractive claims and keep arithmetic outside generation."""

import json
import re
from collections import Counter

from .index_cache import digest, source_digest
from .retrieval import STOP_WORDS

TABLES = {"csv_large", "sql_table"}
PROFILES = {"document": "Document Q&A", "writing": "Documentation · draft",
            "specification": "Specification · exact excerpts",
            "structured": "Structured · data only"}
MAX_CONTEXT_BYTES = 48_000
ABSTAIN = "Insufficient evidence. Narrow the question or choose the governing source and revision."


def judge_applicable(profile, question, status="generated"):
    """Only generated Q&A is eligible, including when the global preference has a judge."""
    if profile != "document" or status != "generated":
        return False
    drafting = r"\b(write|draft|prepare|produce|create|generate|compose|rewrite|revise|update)\b"
    artifact = r"\b(docs?|documentation|documents?|specs?|specifications?|manual|readme|guide|technical design)\b"
    text = question.casefold()
    return not (re.search(r"^(?:please |can you )?document\s", text)
                or (re.search(drafting, text) and re.search(artifact, text)))


def pin(rows, revision):
    """A locator alone can point to multiple chunks or calculations in different revisions."""
    for row in rows:
        row["revision"] = revision
        identity = [row.get("source", row.get("source_file")), revision, row["location"],
                    row["chunk_id"], row["text"]]
        if row.get("source_connector") in TABLES:
            identity.append(row["metadata"])
        row["evidence_id"] = "E" + digest(json.dumps(identity, sort_keys=True, default=str))[:20]
    return rows


def check_revision(pipeline, rows):
    if any(row.get("revision") and row["revision"] != source_digest(pipeline.config, pipeline.source_path)
           for row in rows):
        raise ValueError("Source changed after retrieval. Refresh its index before asking again.")


def budget(rows, limit):
    """Limit total live rows and context bytes across the collection. Keep visible gaps explicit."""
    seen, chosen, live, size = set(), [], 0, 0
    for row in rows:
        key = (row.get("source_file"), row["location"], row["text"])
        if key in seen:
            continue
        seen.add(key)
        if row.get("source_connector") in TABLES:
            live += 1
            if live > limit:
                continue  # keep the best-ranked rows. Naming a file or adding filters narrows further
        size += len(row["text"].encode()) + len((row.get("parent_text") or "").encode())
        if size > MAX_CONTEXT_BYTES:
            break  # rows arrive best first, so the tail is the least useful
        chosen.append(row)
    counts = Counter(r["location"] for r in chosen)
    for row in chosen:
        if counts[row["location"]] > 1:
            row["location"] += f";passage={row['part']}"
    return chosen


def excerpts(generator, question, rows):
    """Only verbatim excerpts with a current in-scope evidence ID can become claims."""
    by_id = {r["evidence_id"]: r for r in rows}
    versions = set()
    for r in rows:
        meta = r.get("metadata", {})
        for key in ("frontmatter.revision", "frontmatter.version", "frontmatter.effective_date"):
            if meta.get(key):
                versions.add((key, str(meta[key])))
    if any(sum(field == key for field, _ in versions) > 1 for key, _ in versions):
        labels = ", ".join(sorted(value for _, value in versions))
        return {"status": "conflicting_scope", "claims": [],
                "answer": f"Multiple revisions were retrieved ({labels}). Filter by revision or effective date."}
    request = ('Select exact complete sentences or lines that directly answer the question. '
               'Return JSON only in this schema {"claims":[{"id":"E…","quote":"exact excerpt"}]}. '
               'Use an empty list for unrelated or insufficient evidence. Do not add a summary. '
               'Question: ' + question)
    evidence = "\n\n".join(f"[{key}] {r['text']}" for key, r in by_id.items())
    raw = generator.answer(request, evidence, [])
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()))
        claims = data["claims"]
        if set(data) != {"claims"} or not isinstance(claims, list) or not 1 <= len(claims) <= 8:
            raise ValueError
        rendered = []
        for item in claims:
            if set(item) != {"id", "quote"}:
                raise ValueError
            row = by_id[item["id"]]
            quote = item["quote"]
            units = re.split(r"(?<=[.!?])\s+|\n+", row["text"].strip())
            if not isinstance(quote, str) or not quote.strip() or quote not in units:
                raise ValueError
            def words(text):
                return set(re.findall(r"\w+", text.lower())) - STOP_WORDS
            if not words(question).intersection(words(quote)):
                raise ValueError
            safe = re.sub(r"([\\`*{}\[\]()<>_#|])", r"\\\1", quote)
            rendered.append(f"• {safe} [{row['location']}]")
        return {"status": "extracted", "claims": claims, "answer": "\n\n".join(rendered)}
    except (ValueError, TypeError, KeyError):
        return {"status": "insufficient", "claims": [], "answer": ABSTAIN}


def respond(generator, question, rows, context, images, profile="document"):
    if profile not in PROFILES:
        raise ValueError("Choose document, writing, specification or structured.")
    data = [r for r in rows if r.get("source_connector") in TABLES]
    calculation_only = data and len(data) == len(rows) and all(r["metadata"]["operation"] != "rows" for r in data)
    if profile == "structured" or calculation_only:
        if not data:
            return {"status": "insufficient", "claims": [], "answer": "Choose a data file and calculation or exact lookup."}
        return {"status": "calculated", "claims": [],
                "answer": "\n\n".join(f"{r['text']} [{r['location']}]" for r in data)}
    if profile == "specification":
        return excerpts(generator, question, rows)
    if profile == "writing":
        question = "Draft documentation from the approved evidence. Cite sources and identify gaps.\n" + question
    return {"status": "generated", "claims": [], "answer": generator.answer(question, context, images)}
