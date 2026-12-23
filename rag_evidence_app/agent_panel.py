"""Run the agent for the selected scope and show what it did."""

import streamlit as st

from rag_core.agent.harness import run
from rag_core.index_cache import digest
from rag_core.retrieval.filters import Filters


def agent_search(collection, agent, question, submitted, request, assistants=(), ask_primary=True, limit=6):
    """Same shape as review_search: (signature, filters, evidence, generate). The answer follows at once."""
    state = st.session_state
    key = digest(repr((agent.name if agent else None, request)))
    if submitted:
        collection.eligible_count = 0
        with st.spinner("Agents are working…"):
            evidence, steps = run(question, agent, collection, assistants, ask_primary, limit)
        state.agent_run = (key, evidence, steps)
    if state.get("agent_run", (None,))[0] != key:
        return None
    _, evidence, steps = state.agent_run
    with st.expander(f"Agent steps · {len(steps)}", expanded=True):
        for number, step in enumerate(steps, 1):
            found = f"{step['found']} result" + ("" if step["found"] == 1 else "s")
            st.text(f"{number}. {step['agent']} → {step['tool']} · {found} · {step['seconds']} s\n   {step['input']}")
            if step["sources"]:
                st.caption(", ".join(step["sources"]))
            if step["error"]:
                st.warning(step["error"])
    if not evidence:
        st.info("The agent found nothing to answer from. Name a report, cell, dimension or topic.")
        return None
    signature = digest(repr((key, [row["evidence_id"] if "evidence_id" in row else row["location"] for row in evidence])))
    return signature, Filters(), evidence, submitted
