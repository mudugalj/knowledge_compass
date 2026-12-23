"""Show observable retrieval steps and pause before generating or judging an answer."""

import re

import streamlit as st

from rag_core.evidence import TABLES
from rag_core.retrieval import selection
from rag_core.tables.xsd import is_schema
from rag_core.metadata import cite_label
from rag_evidence_app.citations import display_location
from rag_evidence_app.search_controls import choose_filters, clear_filters, label


def metadata_summary(row):
    """Keep matched tags distinct from filters that actually restricted search."""
    metadata = row.get("metadata") or {}
    parts = []
    for key, value in metadata.items():
        if not value or not (key.startswith("frontmatter.") or key in {
            "section_type", "description", "query_mode", "query_source", "calls", "column", "sheet", "worksheet", "linked_by", "operation", "table", "unit", "period"
        }):
            continue
        if isinstance(value, list):
            value = ", ".join(map(str, value))
        parts.append(f"{label(key).replace('_', ' ')} = {value}")
    return "   ·   ".join(parts)


SNIPPET = 220  # characters shown on a card before "Inspect match"
TABLE_SNIPPET = 900  # a query result needs its rows visible, not just the SQL


def snippet(row) -> str:
    """Card text without Markdown markers, clipped. Table results show more so their rows are visible."""
    limit = TABLE_SNIPPET if row["source_connector"] in TABLES else SNIPPET
    text = row["text"] if row["source_connector"] in TABLES else re.sub(r"[#*`]+", "", row["text"])
    text = text if row["source_connector"] in TABLES else " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")


def _card(number, row, revision):
    """One evidence card: a readable citation, why it matched, a short snippet and the full detail on demand."""
    with st.container(border=True):
        use = st.checkbox(f"{number} · {cite_label(row)}", value=True, key=f"use_hit_{revision}_{number}")
        if row["source_connector"] in TABLES:
            st.caption("Table result" + (f" · {row['metadata'].get('table')}" if row["metadata"].get("table") else ""))
        elif row.get("score") is not None:
            matched = "  ".join(f":blue-badge[{why}]" for why in row.get("metadata_match") or [])
            st.caption(f"Match {row['score']:.2f}  {matched}")
        st.text(snippet(row))
        with st.expander("Inspect match"):
            if row.get("chunking_version") == "native-v1":
                st.caption("Static source match · " + row["chunking_strategy"])
            elif row["source_connector"] not in TABLES:
                st.caption(f"Hybrid score {row['score']:.3f} · Semantic {row['semantic']:.3f} · "
                           f"Word match {row['lexical']:.3f} · Acronym {row['acronym']:.3f}")
            st.caption(f"{row['source_file']} · {display_location(row['location'])}")
            if tags := metadata_summary(row):
                st.text(tags)
            st.text(row["text"])
            if row.get("parent_text"):
                st.text(row["parent_text"])
    return use


def _preview(rows, revision):
    """Two cards per row so more evidence fits on screen. Table and SQL results use the full width."""
    selected, pending = [], []
    columns = None
    for number, row in enumerate(rows, start=1):
        if row["source_connector"] in TABLES:
            columns = None
            selected.append(_card(number, row, revision))
            continue
        if columns is None or len(pending) == 2:
            columns, pending = st.columns(2, gap="small"), []
        with columns[len(pending)]:
            selected.append(_card(number, row, revision))
        pending.append(number)
    return selection.approved_evidence(rows, selected)


def _retrieve(collection, question, limit, filters, plans, signature, pool):
    state = st.session_state
    state.pop("review", None)
    state.pop("result", None)
    with st.spinner("Retrieving passages and checking linked tables…"):
        rows = collection.retrieve(question, limit, filters, csv_plans=plans)
        for _, pipeline in collection.pipelines:
            if pipeline.vectors_loaded:
                pipeline.load_vectors(pool)
    state.review_number = state.get("review_number", 0) + 1
    state.review = (signature, rows, filters, collection.eligible_count)


def review_search(collection, question, limit, plans, signature, pool, submitted, images, online=False):
    """Return approved rows only on Generate. Widget reruns never repeat a model call."""
    state = st.session_state
    if submitted:
        clear_filters()
        if not all(ready for _, ready in collection.cache_status()):
            st.warning("A source changed. Open Manage indexes to refresh it before searching.")
            return None
        for _, pipeline in collection.pipelines:
            if (pipeline.config.vector_backend, pipeline.snapshot) in pool:
                pipeline.load_vectors(pool)
        options = collection.filter_choices()
        filters = selection.question_filters(question, options)
        state.filter_fields = list(filters.fields)
        for field, values in filters.fields.items():
            state["filter_value_" + field] = values
        _retrieve(collection, question, limit, filters, plans, signature, pool)
    if "review" not in state or state.review[0] != signature:
        state.pop("review", None)
        state.pop("result", None)
        return None
    _, rows, filters, eligible = state.review
    collection.eligible_count = eligible
    st.html('<div class="rag-target" id="answer-trace"></div>')
    with st.expander("Search plan and evidence", expanded="result" not in state and not state.pop("generating", False)):
        if state.get("ask_profile") == "structured":
            st.caption("Review the selected table evidence. The answer uses only the results you keep.")
        else:
            st.caption("Retrieval complete. Review the matches before sending evidence to the answer model or judge.")
        family_result = any(row.get("metadata", {}).get("family_summary") for row in rows)
        if collection.pipelines and not family_result:
            st.write(f"**{eligible:,} eligible chunks** across {len(collection.pipelines)} document indexes. "
                     "Hybrid search combines meaning, word matches and acronyms.")
        if collection.native:
            st.caption("Static search uses syntax trees or schema names. A matching call name can have multiple definitions.")
        if collection.tables:
            hits = [r["metadata"]["schema"] for r in rows if r.get("metadata", {}).get("schema")]
            summary = next((r["metadata"]["dimension_count"] for r in rows
                            if r.get("metadata", {}).get("dimension_count")), None)
            families = next((r["metadata"]["family_summary"] for r in rows
                             if r.get("metadata", {}).get("family_summary")), None)
            if families:
                groups = families["groups"]
                label_text = "family" if len(groups) == 1 else "families"
                st.write(f"**{len(groups)} product {label_text}** · {sum(g['cells'] for g in groups):,} mapped cells")
                st.caption("Counted distinct keys across all matched cells. Semantic ranking and the preview "
                           "limit do not restrict this calculation.")
            elif summary:
                st.write(f"**{summary['count']} distinct referenced XSD types** · "
                         f"{summary['references']} field references · {len(summary['sections'])} sections")
                st.caption("Checked the full schema for exact member labels or keys. Each referenced XSD type "
                           "counts once, regardless of the preview limit.")
            elif hits:
                total = hits[0]["total"]
                refs = sum(len(h["references"]) for h in hits)
                st.write(f"**{len(hits)} of {total} schema matches** · {refs} field references shown")
                st.text(f"Matched by {hits[0]['match']} label or key · " + " ".join(hits[0]["terms"]))
                if len(hits) < total:
                    st.warning("Showing a subset. Increase Results to retrieve or search for a more specific label.")
            else:
                count = len(collection.tables)
                st.write(f"**{sum(r['source_connector'] in TABLES for r in rows)} table results** "
                         f"from {count} available {'table' if count == 1 else 'tables'}.")
        applied = [f"{label(k)} = {', '.join(values)}" for k, values in filters.fields.items()]
        if filters.topic:
            applied.append(f"Topic = {filters.topic} (minimum {filters.min_similarity:g})")
        st.text("Applied filters · " + (" · ".join(applied) if applied else "Dataset selection only"))
        if collection.tables:
            for file in dict.fromkeys(r["source_file"] for r in rows if r["source_connector"] in TABLES):
                info = next(r["metadata"] for r in rows if r["source_file"] == file)
                st.text(f"{file} · {info.get('table', 'Direct CSV')} · {info['operation']} {info.get('column', '')}"
                        f" · {' · '.join(info.get('linked_by', []))}")
        if collection.pipelines and not family_result:
            proposed = choose_filters(collection, filters)
            if proposed != filters:
                st.info("Apply your changes to refresh the evidence before continuing.")
                if st.button("Apply and retrieve again"):
                    _retrieve(collection, question, limit, proposed, plans, signature, pool)
                    st.rerun()
                return None
        if not rows:
            if plans == {} and collection.tables:
                st.info("Table lookups are off. Select Automatic or Choose a file and try again.")
            elif any(map(is_schema, collection.tables)):
                st.info('No schema match. Try Find followed by a quoted member label, such as '
                        'Find "Loans and Advances", or use an exact filter such as element=enumeration. '
                        'Only the selected imports are searched.')
            else:
                st.info("No evidence matched. Revise the question, filters or table lookup and try again.")
            return None
        if collection.tables and plans is None and not any(r["source_connector"] in TABLES for r in rows):
            st.caption("No table matched automatically. Choose a file under Table lookups to include its data.")
        st.write("**Keep the evidence you want to use**")
        selected = _preview(rows, state.review_number)
        if images:
            st.caption("Image mode can also include up to three eligible PDF pages from the checked evidence.")
        approved_online = True
        if online:
            st.warning("Anthropic will receive the question, approved evidence and any attached pages. "
                       "A hosted judge also receives the answer.")
            key = (state.review_number, tuple(row["evidence_id"] for row in selected))
            approved_online = st.checkbox("I can send this selection to Anthropic.", key=f"approval_{key}")
        generate = st.button("Generate answer", type="primary", disabled=not selected or not approved_online,
                             on_click=state.update, kwargs={"generating": True})
    approved = (signature, state.review_number, tuple(r["evidence_id"] for r in selected))
    if state.get("result") and state.result[0] != approved:
        state.pop("result")
    return approved, filters, selected, generate and approved_online and bool(selected)

