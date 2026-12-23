"""Reference-based evaluation. Neither retrieval nor answer generation sees the checklist."""

import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .datasets import index_dir
from .index_cache import digest


def dataset_scope(dataset):
    """Separate reference sets by dataset and membership, independent of model and method."""
    members = sorted((m["path"], m.get("import_id", "")) for m in dataset.members)
    return digest(json.dumps([dataset.name, members], ensure_ascii=False))


def _reference_dir(scope):
    return index_dir() / "data" / "references" / digest(scope)


def question_key(question):
    # Preserve case for source identifiers and database keys.
    return digest(" ".join(question.split()))


def _unique(lines):
    return list(dict.fromkeys(s.strip() for s in lines if s.strip()))


def save_reference(scope, question, expected, facts):
    item = {"question": question.strip(), "expected": _unique(expected), "facts": _unique(facts)}
    if not item["question"] or not (item["expected"] or item["facts"]):
        raise ValueError("Enter a question and at least one expected location or required fact.")
    folder = _reference_dir(scope)
    folder.mkdir(parents=True, exist_ok=True)
    item["revision"] = digest(json.dumps(item, sort_keys=True))
    with NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False) as tmp:
        json.dump(item, tmp, ensure_ascii=False, indent=2)
    Path(tmp.name).replace(folder / (question_key(question) + ".json"))
    return item


def references(scope):
    items = {}
    for file in sorted(_reference_dir(scope).glob("*.json")):
        data = json.loads(file.read_text(encoding="utf-8"))
        items[question_key(data["question"])] = data
    return items


def evidence_key(row):
    """One unit per source and native location, even for overlapping passages on one page."""
    location = row.get("local_location") or row["location"].rsplit("::", 1)[-1]
    location = re.sub(r";passage=\d+$", "", location)
    return f"{row['source_file']} | {location}"


def draft_claims(answer):
    """Draft a sentence checklist for a reviewer to split or combine as needed."""
    clean = re.sub(r"\[(?:[^\]\n]*::[^\]\n]+|(?:PDF )?page[ =]+\d+)\]", "", answer, flags=re.I)
    statements = re.split(r"\n+|(?<=[.!?])\s+", clean)
    return [s.strip(" \t•*-#") for s in statements if s.strip(" \t•*-#") and not s.strip().endswith(":")]


def ratio(numerator, denominator):
    return {"hits": numerator, "total": denominator, "value": numerator / denominator if denominator else None}


def scores(retrieved, reference, claims=None, reviews=None, relevant=None):
    """Measure distinct locations and distinct required facts. Missing labels stay unscored."""
    expected = set(reference.get("expected", []))
    facts = reference.get("facts", [])
    found = set(retrieved)
    relevant_set = expected if relevant is None else set(relevant)
    hits = len(found & relevant_set)
    supported, covered = set(), set()
    for review in reviews or []:
        if not review["evidence"]:
            continue
        claim = review["claim"]
        if claim not in range(1, len(claims or []) + 1):
            raise ValueError("Unknown claim number.")
        supported.add(claim)
        for number in review["facts"]:
            if number not in range(1, len(facts) + 1):
                raise ValueError("Unknown required fact number.")
            covered.add(number)
    assessed = reviews is not None and claims is not None
    labeled = bool(expected) or relevant is not None
    return {
        "retrieval_precision": ratio(hits, len(found) if labeled else 0),
        "retrieval_recall": ratio(len(expected & found), len(expected)),
        "answer_precision": ratio(len(supported), len(claims) if assessed else 0),
        "answer_recall": ratio(len(covered), len(facts) if assessed else 0),
        "relevance_source": "reviewer" if relevant is not None else "reference" if expected else None,
        "uncredited_locations": sorted(found - relevant_set) if labeled else [],
        "assessed": assessed,
        "has_facts": bool(facts),
        "missing_evidence": sorted(expected - found),
        "missing_facts": [fact for i, fact in enumerate(facts, 1) if i not in covered] if assessed else [],
        "unsupported_claims": [c for i, c in enumerate(claims or [], 1) if i not in supported] if assessed else [],
    }


def validate_matches(matches, claims, evidence_ids, facts):
    """Reject incomplete reviews, invalid references and invented evidence IDs."""
    if not isinstance(matches, list) or len(matches) != len(claims):
        raise ValueError("The judge must assess every claim once.")
    seen = set()
    for item in matches:
        if not isinstance(item, dict):
            raise ValueError("Invalid claim assessment.")
        claim, ids, covered = item.get("claim"), item.get("evidence"), item.get("facts")
        if type(claim) is not int or claim not in range(1, len(claims) + 1) or claim in seen:
            raise ValueError("Invalid or repeated claim number.")
        if not isinstance(ids, list) or any(not isinstance(key, str) or key not in evidence_ids for key in ids):
            raise ValueError("Unknown evidence identifier.")
        if not isinstance(covered, list) or any(type(i) is not int or i not in range(1, len(facts)+1) for i in covered):
            raise ValueError("Unknown required fact.")
        if covered and not ids:
            raise ValueError("A required fact needs supporting evidence.")
        seen.add(claim)
    return matches

