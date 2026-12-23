"""Display reviewed measurements separately from optional judge ratings."""

import json
from datetime import datetime, timezone

import streamlit as st

from rag_core.datasets import index_dir
from rag_core.evaluation import question_key, references, scores

METRICS = {
    "retrieval_precision": (
        "Retrieval precision",
        "Of the distinct locations search returned before you removed any, what share was relevant? "
        "Several passages from one page count once.",
        "Relevant locations ÷ all retrieved locations",
    ),
    "retrieval_recall": (
        "Retrieval recall",
        "How much of the expected evidence did search find? This uses the independent location list, "
        "even when you adjust relevance for precision.",
        "Expected locations found ÷ all expected locations",
    ),
    "answer_precision": (
        "Answer precision",
        "How many reviewed claims have supporting evidence? A claim needs at least one citation "
        "marked as supporting it. A page link alone is insufficient.",
        "Supported claims ÷ all reviewed claims",
    ),
    "answer_recall": (
        "Answer recall",
        "How many distinct facts from the independent checklist are covered by supported claims? "
        "Repeating the same fact earns no extra credit.",
        "Required facts covered ÷ all required facts",
    ),
}


def current_reference(record):
    return references(record["dataset_scope"]).get(question_key(record["question"]), {})


def explain_score(key, values):
    """Explain actual counts or the specific missing input behind an unavailable score."""
    item = values[key]
    hits, total = item["hits"], item["total"]
    if key == "retrieval_precision":
        if not values["relevance_source"]:
            return "Label relevant locations or add expected evidence."
        if not total:
            return "Search returned no locations to assess."
        if values["relevance_source"] == "reviewer":
            return f"You marked {hits} of {total} retrieved locations relevant."
        return f"{hits} of {total} retrieved locations matched the reference list."
    if key == "retrieval_recall":
        if not total:
            return "Add expected locations in Reference questions."
        return f"Search found {hits} of {total} expected locations."
    if key == "answer_recall" and not values["has_facts"]:
        return "Add required facts in Reference questions."
    if not values["assessed"]:
        return "Review the claims in Evaluation → Latest answer."
    if key == "answer_precision":
        if not total:
            return "There were no factual claims to assess."
        return f"Cited evidence supports {hits} of {total} reviewed claims."
    return f"Supported claims cover {hits} of {total} distinct required facts."


def show_metrics(values):
    for column, (key, (label, definition, formula)) in zip(st.columns(4), METRICS.items()):
        item = values[key]
        value = item["value"]
        reason = explain_score(key, values)
        column.metric(label, "N/A" if value is None else f"{value:.0%}",
                      help=f"{definition}\n\n**Calculation**  \n{formula}.\n\n{reason}")
        column.caption(reason)
    for field, name in (("uncredited_locations", "Retrieved locations outside the relevance list"),
                        ("missing_evidence", "Missing evidence"), ("missing_facts", "Missing facts"),
                        ("unsupported_claims", "Unsupported claims")):
        if values[field]:
            with st.expander(f"{name} · {len(values[field])}", expanded=True):
                for item in values[field]:
                    st.text("• " + item)


def save_review(record, reference, values, reviewer, matches):
    """Persist the counts and review decisions locally without copying the answer."""
    folder = index_dir() / "data"
    folder.mkdir(parents=True, exist_ok=True)
    item = {"timestamp": datetime.now(timezone.utc).isoformat(), "run": record["timestamp_utc"],
            "question_id": question_key(record["question"]), "dataset_scope": record["dataset_scope"],
            "reference": reference.get("revision"), "reviewer": reviewer, "metrics": values, "matches": matches}
    with (folder / "evaluation_scores.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(item, ensure_ascii=False) + "\n")
    st.session_state.last_score = (item["run"], item["reference"], reviewer, values)


def run_metrics(record):
    reference = current_reference(record)
    last = st.session_state.get("last_score")
    values = scores(record["retrieved_locations"], reference)
    if last and last[:2] == (record["timestamp_utc"], reference.get("revision")):
        st.caption(f"Reviewed by {last[2]}")
        values = last[3]
    elif not reference:
        st.caption("Add independent evidence and facts in Evaluation to measure recall.")
    else:
        st.caption("Retrieval uses all initial matches. Answer scores need a claim review.")
    show_metrics(values)
    st.page_link("pages/4_Evaluation.py", label="Evaluate this answer", icon=":material/fact_check:")

