"""Index upkeep for one saved dataset: status, refresh, rewrite, and filter metadata."""

import streamlit as st

from rag_core.collection import RAGCollection
from rag_core.datasets import index_dir, resolve_sources
from rag_core.index_cache import Status
from rag_core.local_models import configured, ready as model_ready
from rag_evidence_app.index_controls import start_job
from rag_evidence_app.search_controls import clear_filters


def _jobs(dataset):
    """Return (rows, ready, pending) for each saved member and chunking method."""
    members = [m for m in resolve_sources(dataset) if not m.get("issue")]
    collection = RAGCollection(members, dataset.methods[0], dataset.model, configured(False),
                               cache_dir=index_dir(), vector_backend=dataset.backend)
    rows, ready, pending = [], [], []
    for source, pipeline in collection.pipelines:
        status = pipeline.inspect_index(summary_only=True)
        method = source.get("chunking") or dataset.methods[0]
        label = status.value
        if status == Status.READY:
            label = f"Ready · {pipeline.index_stats['chunk_count']:,} chunks"
            if pipeline.index_stats.get("metadata_cleared"):
                label += " · tags cleared"
        rows.append({"File": source["label"], "Chunking": method, "Status": label})
        (ready if status == Status.READY else pending).append((source["label"], method, pipeline))
    issues = [{"File": m["label"], "Chunking": "—", "Status": m["issue"]}
              for m in resolve_sources(dataset) if m.get("issue")]
    return rows + issues, ready, pending


def index_admin(name, dataset):
    state = st.session_state
    if "metadata_notice" in state:
        st.success(state.pop("metadata_notice"))
    rows, ready, pending = _jobs(dataset)
    st.dataframe(rows, hide_index=True, width="stretch", alt=f"Index status for each file in {name}")
    cols = st.columns(3)
    cols[0].metric("Ready indexes", len(ready))
    cols[1].metric("Pending indexes", len(pending))
    cols[2].metric("Chunks", sum(p.index_stats["chunk_count"] for _, _, p in ready))

    if pending:
        st.info(f"{len(pending)} indexes need work. Saved vectors are reused for the rest.")
        if st.button("Index new or changed files", type="primary", icon=":material/sync:",
                     disabled=not model_ready(dataset.model), key=f"admin_index_{name}"):
            start_job(pending)
    else:
        st.success("Every index is up to date.")

    if ready:
        with st.expander("Rewrite saved indexes"):
            st.caption("Re-embeds the chosen files from their source. Use after changing the chunking code or the model files.")
            chosen = st.multiselect("Indexes to rewrite", range(len(ready)), key=f"admin_rewrite_{name}",
                                    format_func=lambda i: f"{ready[i][0]} · {ready[i][1]}")
            if st.button("Rewrite chosen indexes", disabled=not chosen, key=f"admin_rewrite_go_{name}"):
                start_job([ready[i] for i in chosen], rewrite=True)

        tagged = [r for r in ready if r[1].endswith("+metadata")]
        if tagged:
            with st.expander("Clear or restore filter metadata"):
                st.caption("Clearing removes filter fields and resets the current search. Source files, passages, "
                           "headings, citations, vectors and past logs stay available.")
                picked = st.multiselect("Metadata to manage", range(len(tagged)), key=f"admin_meta_{name}",
                                        format_func=lambda i: f"{tagged[i][0]} · {tagged[i][1]}")
                confirm = st.checkbox("Clear saved filter fields for the chosen indexes", key=f"admin_meta_ok_{name}")
                clear = st.button("Clear current metadata", disabled=not picked or not confirm, key=f"admin_clear_{name}")
                restore = st.button("Restore metadata from source", disabled=not picked, key=f"admin_restore_{name}")
                if clear or restore:
                    try:
                        for i in picked:
                            tagged[i][2].set_metadata(enabled=restore)
                    except (ValueError, OSError, KeyError) as exc:
                        st.error(f"Metadata update stopped. Refresh and review your selection. {exc}")
                        st.stop()
                    state.metadata_notice = "Filter metadata restored." if restore else "Filter metadata cleared."
                    clear_filters()
                    for key in ("result", "collection", "collection_key", "vector_pool"):
                        state.pop(key, None)
                    st.rerun()
