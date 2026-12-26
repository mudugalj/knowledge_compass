"""From approved evidence to a checked answer: budget, short citation numbers, and what the answer could not copy."""

from collections import Counter
import json
import re

from . import tracing
from .config import digest
from .models import cited_locations, numbered_evidence

TABLE = "sql_table"  # source_connector of rows read from a table
MAX_CONTEXT_BYTES = 48_000


def pin(rows, revision):
    """A locator alone can point to multiple chunks or calculations in different revisions."""
    for row in rows:
        row["revision"] = revision
        identity = [row.get("source", row.get("source_file")), revision, row["location"],
                    row["chunk_id"], row["text"]]
        if row.get("source_connector") == TABLE:
            identity.append(row["metadata"])
        row["evidence_id"] = "E" + digest(json.dumps(identity, sort_keys=True, default=str))[:20]
    return rows


def budget(rows, limit):
    """Limit total live rows and context bytes across the collection. Keep visible gaps explicit."""
    seen, chosen, live, size = set(), [], 0, 0
    for row in rows:
        key = (row.get("source_file"), row["location"], row["text"])
        if key in seen:
            continue
        seen.add(key)
        if row.get("source_connector") == TABLE:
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


def respond(generator, question: str, rows: list[dict]) -> dict:
    """Generate the answer. When every row is an exact table result, that result is the answer: no model needed."""
    if all(r.get("source_connector") == TABLE for r in rows):
        return {"status": "calculated", "answer": "\n\n".join(f"{r['text']} [{r['location']}]" for r in rows)}
    # The model cites short numbers; the answer carries the exact locations the app links to.
    with tracing.span("prompt.build", "stage", passages=len(rows)) as step:
        numbered, labels = numbered_evidence(rows)
        step.set(chars=len(numbered), labels=list(labels))
    with tracing.span("generate", "model", model=getattr(generator, "model", type(generator).__name__)) as step:
        raw = generator.answer(question, numbered)
        step.set(chars=len(raw))
    with tracing.span("citations.map", "check") as step:
        answer = cited_locations(raw, labels)
        cited = sorted(set(re.findall(r"\bS(\d+)\b", raw)), key=int)
        step.set(cited=[f"S{n}" for n in cited], unknown=[f"S{n}" for n in cited if f"S{n}" not in labels])
    answer, removed = without_images(answer)
    if removed:
        tracing.note(images_removed=removed)
    return {"status": "generated", "answer": answer}


IMAGE = re.compile(r"!\[([^\]\n]*)\]\(([^)\s]*)[^)]*\)")


def without_images(answer):
    """A generated answer never carries a Markdown image: a browser would fetch its URL when the answer is shown,
    which can leak data after a prompt injection. The alt text stays. Returns (answer, number removed)."""
    count = 0

    def replace(match):
        nonlocal count
        count += 1
        return f"[image not shown{': ' + match[1].strip() if match[1].strip() else ''}]"
    return IMAGE.sub(replace, str(answer)), count


_CODE = re.compile(r"\b(?:[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+|[A-Z]{1,3}[0-9]{1,5})\b")  # B2_2_I, BU_0003, C29
_NUMBER = re.compile(r"(?<![\w.,])\d+(?:,\d{3})*(?:\.\d+)?(?![\w])")


def _flat(text):
    return re.sub(r"(?<=\d),(?=\d)", "", str(text)).casefold()


def ungrounded(answer, evidence, question=""):
    """Numbers and codes in an answer that appear nowhere in the evidence or the question.

    A small model can drop a digit or swap one cell for its neighbour (C20 for C29) while the prose reads fine.
    Report codes, cell addresses, rule ids, element names and multi-digit numbers must be copied, so each one is
    checked against the text it should have been copied from. Citations are left out of the check."""
    body = re.sub(r"\[[^\]\n]*\]", " ", answer or "")
    haystack = _flat(" ".join([question] + [f"{r.get('text', '')} {r.get('parent_text') or ''} {r.get('location', '')}"
                                            for r in evidence]))
    found = [m for m in _CODE.findall(body) if not re.fullmatch(r"S\d+", m)] + [n for n in _NUMBER.findall(body) if len(_flat(n).replace(".", "")) >= 2]
    return [value for value in dict.fromkeys(found) if _flat(value) not in haystack]
