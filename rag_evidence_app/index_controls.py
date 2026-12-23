"""Share destination choice and job progress between both Streamlit pages."""

import os

import streamlit as st

from rag_core.vectors import BACKENDS
from rag_evidence_app.jobs import IndexJob


def destination():
    state = st.session_state
    default = state.get("vector_destination", os.getenv("RAG_VECTOR_BACKEND", "memory"))
    state.setdefault("destination_widget", default if default in BACKENDS else "memory")
    backend = st.radio("Load vectors into", list(BACKENDS), format_func=BACKENDS.get,
                       key="destination_widget", horizontal=True)
    state.vector_destination = backend
    if backend == "chroma":
        st.caption("Chroma saves a searchable copy on this machine. Existing embeddings are reused.")
    else:
        st.caption("NumPy keeps search vectors in this session. Saved embeddings remain on disk.")
    return backend


def start_job(jobs, rewrite=False):
    job = IndexJob(jobs, rewrite)
    st.session_state.index_job = job
    job.start()
    # Tiny cached loads often finish before the progress panel is needed.
    if job.done.wait(0.12):
        st.rerun()
    # Render in the same run so Streamlit keeps the file picker and grid mounted.
    _progress()
    st.stop()


@st.fragment(run_every=0.5)
def _progress():
    job = st.session_state.index_job
    if job.done.is_set():
        st.rerun()
    fraction, message = job.progress
    st.progress(fraction, text=message)
    if st.button("Cancel indexing", disabled=job.cancel.is_set()):
        job.cancel.set()
    if job.cancel.is_set():
        st.info("Stopping after the current read or model call. Unfinished work will be discarded.")
    else:
        st.caption("Cancel stops this queue. Completed snapshots stay available.")


def monitor_job():
    """Keep cancellation reachable even if the user navigates to the question page."""
    state = st.session_state
    job = state.get("index_job")
    if job is None:
        return
    if not job.done.is_set():
        _progress()
        st.stop()
    state.pop("index_job")
    state.setdefault("vector_pool", {}).update(job.loaded)
    state.pop("collection_key", None)
    state.pop("result", None)
    if job.error:
        st.error(f"{job.completed} completed · {len(job.failures)} failed. {job.error}")
    elif job.cancelled:
        st.warning(f"Cancelled. {job.completed} entries finished. Previously saved indexes are preserved.")
    else:
        st.success(f"Loaded {job.completed} indexes into {BACKENDS[state.vector_destination]}.")
