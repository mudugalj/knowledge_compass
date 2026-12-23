"""Detect, select, and sequentially index supported local sources."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

RAG_WORK_ROOT = Path(__file__).resolve().parents[2]
if str(RAG_WORK_ROOT) not in sys.path:
    sys.path.insert(0, str(RAG_WORK_ROOT))

from rag_evidence_app.index_controls import destination, monitor_job, start_job
from rag_evidence_app.source_grid import choose_files
from rag_core.local_models import disk_mode, model_name
from rag_evidence_app.workspace import workspace
from rag_core.local_models import configured, ready as model_ready
from rag_evidence_app.import_controls import attach_imports, data_settings, import_controls
from rag_evidence_app.search_controls import clear_filters
from rag_chunking import STRATEGIES  # noqa: E402
from rag_core.secrets import load_local_env  # noqa: E402
from rag_evidence_app.browser import path_input, require_local_session
from rag_core.datasets import Dataset, index_dir
from rag_core.connectors.capabilities import is_document, file_size
from rag_core.tables.bulk import table_bindings
from rag_evidence_app.dataset_controls import manage_dataset, dataset_name, dataset_actions, save_selection
from rag_evidence_app.collection import discover_sources, RAGCollection  # noqa: E402

load_local_env()

RAG_VERSION = 20
DEFAULT_SOURCE = os.environ.get("RAG_SOURCE_PATH", "")
CORE_STRATEGIES = ["fixed", "structure", "hierarchical", "semantic"]
ANSWER_MODEL = configured(False)
FORMAT_ORDER = ["PDF", "PowerPoint", "Excel", "CSV", "JSON", "Markdown", "Python", "Java", "Scala", "XML / XSD", "SQLite", "DuckDB", "MySQL"]

st.set_page_config(page_title="Build RAG Index", page_icon="🧱", layout="wide")
require_local_session()
workspace("Index")
st.title("Manage indexes")
monitor_job()
st.caption("Choose a file or folder. The app checks each file against its saved index before doing any work.")

state = st.session_state
if "dataset_notice" in state:
    st.success(state.pop("dataset_notice"))
editing, saved = manage_dataset()
if "next_encoder" in state:
    state.index_model = state.pop("next_encoder")
state.dataset_draft = None
for key, value in state.get("builder_settings", {}).items():
    state.setdefault(key, value)
location = path_input(DEFAULT_SOURCE)
state["rag_selected_sources"] = []
detected_sources, discovery_messages = discover_sources(location)
if any(src["format"] == "PDF" for src in detected_sources):
    pdf_mode = st.radio("PDF handling", ["PDF text + retrieved page images", "PDF text only"],
                        horizontal=True, key="rag_pdf_mode")
    for source in detected_sources:
        if source["format"] == "PDF":
            source["connector"] = "pdf_images" if pdf_mode.endswith("images") else "pdf_text"

if discovery_messages:
    if any("Cannot parse" in msg for msg in discovery_messages):
        st.warning("Some files could not be read. Clean them up and re-upload them. See Discovery report.")
    with st.expander(f"Discovery report · {len(detected_sources)} supported · {len(discovery_messages)} skipped or unavailable",
                     expanded=not detected_sources):
        st.text("\n".join(discovery_messages[:100]))
        st.caption("Convert unsupported files to a supported format before indexing.")

configured_mysql = bool(os.environ.get("RAG_MYSQL_HOST") and os.environ.get("RAG_MYSQL_DATABASE"))
if configured_mysql:
    detected_sources.append({
        "path": f"mysql://{os.environ['RAG_MYSQL_DATABASE']}",
        "label": f"MySQL · {os.environ['RAG_MYSQL_DATABASE']}",
        "connector": "mysql", "format": "MySQL", "size_bytes": 0,
    })

available_formats = set(source["format"] for source in detected_sources)
name_for_dataset = dataset_name(location, editing, detected_sources) if location or detected_sources else ""
if not location.strip() and detected_sources:
    st.info("Choose a file or folder above to start a dataset. The configured MySQL database appears here "
            "only after you pick a location, and stays unchecked until you tick it.")
    st.stop()
if not detected_sources:
    st.info("No supported files were found. Choose a document, presentation, spreadsheet, CSV, XML, XSD, JSON, code file or database.")
    st.stop()

format_counts = {
    format_name: sum(source["format"] == format_name for source in detected_sources)
    for format_name in FORMAT_ORDER if format_name in available_formats
}
st.subheader("Detected formats")
st.caption("Documents use chunking. CSV, JSON, XML, XSD and large Excel files use queries. "
           "Code uses static syntax trees. File descriptions help choose the right table.")

for name in format_counts:
    state.setdefault(f"rag_format_{name}", name not in {"MySQL", "Python", "Java", "Scala"})
actions = st.columns([1.4, 1.4, 3])
if actions[0].button("Select all detected formats", key="rag_select_all_button"):
    for format_name in format_counts:
        st.session_state[f"rag_format_{format_name}"] = True
if actions[1].button("Clear format selection", key="rag_clear_formats_button"):
    for format_name in format_counts:
        st.session_state[f"rag_format_{format_name}"] = False

selected_formats = []
format_cols = st.columns(min(4, len(format_counts)))
for number, (format_name, count) in enumerate(format_counts.items()):
    with format_cols[number % len(format_cols)]:
        checked = st.checkbox(f"{format_name} ({count})", key=f"rag_format_{format_name}")
        if checked:
            selected_formats.append(format_name)

selected_sources = [source for source in detected_sources if source["format"] in selected_formats]
attach_imports(selected_sources)
bulk = data_settings(selected_sources)
documents = any(is_document(src) and src["path"] not in state.get("skipped_paths", set()) for src in selected_sources)
EMBED_MODEL = state.get("index_model", configured(True)) if disk_mode() else configured(True)
backend = state.get("vector_destination", "memory")
strategies = ["fixed+metadata"]  # Compatibility setting for manifests without document indexes.
cores = []
if documents:
    st.subheader("Search index")
    with st.container(border=True, key="index_settings"):
        encoder, store = st.columns(2, gap="medium")
        with encoder:
            st.caption("Embedding model")
            st.write(model_name(EMBED_MODEL))
            st.page_link("pages/2_Datasets_and_models.py", label="Change models", icon=":material/tune:")
        with store:
            backend = destination()

    st.markdown("**Chunking**")
    st.caption("Select at least one method. Each builds a separate index. Compare them one at a time on the question page.")
    state.setdefault("core_fixed", True)
    core_cols = st.columns(len(CORE_STRATEGIES))
    cores = [name for i, name in enumerate(CORE_STRATEGIES) if core_cols[i].checkbox(
        STRATEGIES[name]["label"], key=f"core_{name}")]
    state.setdefault("rag_addon_metadata", True)
    metadata = st.checkbox("Include metadata and enable filters", key="rag_addon_metadata")
    if not metadata:
        st.warning("Metadata filtering will be unavailable. Scoring more passages can slow searches. "
                   "Your existing metadata-enabled indexes will stay on disk.")
    else:
        st.caption("Use source, page, heading, section type and available Markdown fields to narrow retrieval.")
    strategies = [name + ("+metadata" if metadata else "") for name in cores]
state.builder_settings = {k: state[k] for k in state if k.startswith(("rag_format_", "core_"))
                          or k in ("rag_pdf_mode", "rag_addon_metadata")}
state.rag_strategies = strategies
if not strategies:
    state.rag_selected_sources = []
    st.warning("Select a core method. Metadata alone cannot split a document.")
    st.stop()
if state.get("rag_chunking_strategy") not in strategies:
    state.rag_chunking_strategy = strategies[0]
if "semantic" in cores:
    st.info("Semantic chunking also embeds sentences to find boundaries. Allow extra time.")

if not selected_sources:
    st.info("Select a format to see saved indexes.")
    st.stop()

st.subheader("Files and index status")
st.button("Refresh status", help="Check for new files and edits without running the embedding model.")
collections = {name: RAGCollection(selected_sources, name, EMBED_MODEL, ANSWER_MODEL,
               rag_version=RAG_VERSION, cache_dir=index_dir(), vector_backend=backend)
               for name in strategies}
included, ready, pending = choose_files(selected_sources, collections)
state.rag_selected_sources = included
pool = state.setdefault("vector_pool", {})
wanted = {(backend, p.snapshot) for _, _, p in ready}
for key in list(pool):
    if key not in wanted:
        del pool[key]
unloaded = [(name, method, p) for name, method, p in ready if (backend, p.snapshot) not in pool]
cols = st.columns(4)
cols[0].metric("Included files", len(included))
if documents:
    cols[1].metric("Methods", len(strategies))
    cols[2].metric("Ready chunks", sum(p.index_stats["chunk_count"] for _, _, p in ready))
    cols[3].metric("Pending indexes", len(pending))
else:
    cols[1].metric("Size", file_size(sum(src["size_bytes"] for src in included)))
    cols[2].metric("Saved tables", sum(len(table_bindings(src["binding"])) for src in included
                                       if src.get("binding") and not src.get("bulk_pending")))
    cols[3].metric("Pending imports", sum(bool(src.get("bulk_pending")) for src in included))
if not included:
    st.info("All files are skipped. Check Include beside a file to use it.")
    st.stop()

if documents:
    st.caption("Included size · " + file_size(sum(src["size_bytes"] for src in included)))
if not import_controls(included, bulk):
    st.stop()

selection = Dataset.capture(name_for_dataset, location, included, EMBED_MODEL, strategies, backend)
can_save = dataset_actions(selection, saved, bool(pending))
if pending:
    st.info(f"{len(pending)} indexes need work. Saved vectors are reused for the remaining files.")
    if st.button("Index new or changed sources", type="primary",
                 disabled=not can_save or not model_ready(EMBED_MODEL)):
        update = bool(saved and saved.name == selection.name)
        if selection == saved or save_selection(selection, update):
            start_job(pending + unloaded)
else:
    st.success("Ready for questions. Tables and code are read on demand.")
    if unloaded and st.button("Load saved vectors now", help="Optional. Search also loads vectors on demand."):
        start_job(unloaded)
    if ready and not unloaded:
        st.caption(f"All selected indexes loaded into {backend}.")
    st.page_link("app.py", label="Ask a question", icon="🔎")

if "metadata_notice" in state:
    st.success(state.pop("metadata_notice"))
if ready:
    with st.expander("Advanced · rewrite saved indexes"):
        selected = st.multiselect("Indexes to rewrite", range(len(ready)),
                                  format_func=lambda i: f"{ready[i][0]} · {ready[i][1]}")
        if st.button("Rewrite chosen indexes", disabled=not selected):
            start_job([ready[i] for i in selected], rewrite=True)

    tagged = [(name, method, p) for name, method, p in ready if method.endswith("+metadata")]
    if tagged:
        with st.expander("Clear or restore current metadata"):
            st.caption("Choose saved indexes. Clearing removes filter fields and resets the current search. "
                       "Source files, passages, headings, citations, vectors and past logs remain available.")
            indexes = st.multiselect("Metadata to manage", range(len(tagged)),
                                     format_func=lambda i: f"{tagged[i][0]} · {tagged[i][1]}")
            confirm = st.checkbox("Clear saved filter fields for the chosen indexes")
            clear = st.button("Clear current metadata", disabled=not indexes or not confirm)
            restore = st.button("Restore metadata from source", disabled=not indexes)
            if clear or restore:
                try:
                    for i in indexes:
                        tagged[i][2].set_metadata(enabled=restore)
                except (ValueError, OSError, KeyError) as exc:
                    st.error(f"Metadata update stopped. Refresh status and review your selection. {exc}")
                    st.stop()
                state.metadata_notice = "Filter metadata restored." if restore else "Filter metadata cleared."
                clear_filters()
                for key in ("result", "collection", "collection_key", "vector_pool"):
                    state.pop(key, None)
                st.rerun()

if any(source["connector"] in {"sqlite", "duckdb", "mysql"} for source in included):
    st.caption("Database connections read schema names directly. No row embeddings are created.")
