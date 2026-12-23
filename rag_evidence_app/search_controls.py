"""Streamlit controls for narrowing search independently of the chunking method."""

import streamlit as st
from rag_core.retrieval.filters import Filters

LABELS = {"heading_path": "Heading", "section_type": "Section type", "source_type": "Source type"}


def label(key):
    if key.startswith("frontmatter."):
        return "Markdown · " + key.removeprefix("frontmatter.")
    return LABELS.get(key, key.capitalize())


def clear_filters():
    for key in list(st.session_state):
        if key.startswith("filter_"):
            del st.session_state[key]


def choose_filters(collection, applied):
    options = collection.filter_choices()
    for name, values in applied.fields.items():
        options[name] = list(dict.fromkeys(options.get(name, []) + values))
    selected = {}
    with st.expander("Refine the search", expanded=False):
        st.caption("Choose any value within a field. A passage must match every field you use.")
        fields = st.multiselect("Filter by", options.keys(), format_func=label,
                                placeholder="Choose fields…", key="filter_fields")
        for key in fields:
            values = st.multiselect(label(key), options[key], key="filter_value_" + key)
            if values:
                selected[key] = values
        topic = st.text_input("Topic similarity (optional)", key="filter_topic",
                              placeholder="Describe a topic in a few words").strip()
        minimum = 0.5
        if topic:
            minimum = st.slider("Minimum cosine similarity", 0.0, 1.0, 0.5, 0.05, key="filter_min")
            st.caption("This embeds your topic once per search. Lower the threshold if too few passages match.")
        st.button("Clear filters", on_click=clear_filters)
    return Filters(selected, topic, minimum)
