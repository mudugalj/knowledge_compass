"""Keep the dataset being edited separate from the dataset used for answers."""

import os
from pathlib import Path

import streamlit as st

from rag_core.collection import discover_sources
from rag_core.datasets import Dataset, existing_indexes, saved_datasets
from rag_core.local_models import EMBEDDERS, configured
from rag_core.workspaces import Workspace, open_workspaces
from rag_evidence_app.import_controls import attach_imports
from rag_evidence_app.search_controls import clear_filters


def _catalog():
    saved = saved_datasets()
    return saved, {**saved, **existing_indexes(saved)}


def _restore_builder(ds: Dataset | None):
    """Set widget defaults before widgets are mounted. New files start unchecked on edit."""
    state = st.session_state
    for key in list(state):
        if key.startswith(("core_", "rag_format_", "bulk_")) or key in {
            "rag_pdf_mode", "rag_addon_metadata", "embedding_picker", "destination_widget",
            "grid_id", "builder_settings", "dataset_name", "dataset_location",
        }:
            state.pop(key, None)
    state.last_source = state.rag_source_path = ds.location if ds else ""
    state.skipped_paths = set()
    state.direct_paths = set()
    state.dataset_imports = {}
    state.source_descriptions = {m["path"]: m["description"] for m in ds.members if "description" in m} if ds else {}
    state.grid_revision = state.get("grid_revision", 0) + 1
    if ds is None:
        return
    state.dataset_location = ds.location
    state.dataset_name = ds.name
    state.vector_destination = ds.backend
    state.index_model = ds.model if ds.model in EMBEDDERS else configured(True)
    state.rag_addon_metadata = ds.methods[0].endswith("+metadata")
    for method in ("fixed", "structure", "hierarchical", "semantic"):
        state["core_" + method] = any(name.split("+")[0] == method for name in ds.methods)
    if any(row["connector"] == "pdf_text" for row in ds.members):
        state.rag_pdf_mode = "PDF text only"
    for row in ds.members:
        state["rag_format_" + row["format"]] = True
        if "import_id" in row:
            state.dataset_imports[row["path"]] = row["import_id"]
        elif row["format"] in {"CSV", "Excel"}:
            state.direct_paths.add(row["path"])


def manage_dataset():
    """Load a saved collection for editing or start an independent selection."""
    state = st.session_state
    saved, choices = _catalog()
    target = state.pop("open_dataset", None)
    if target in choices:
        state.edit_dataset = target
    if state.get("edit_dataset") not in choices:
        previous = state.get("editing")
        state.edit_dataset = previous if previous in choices else None
    if choices:
        menu, add = st.columns([4, 1.3], vertical_alignment="bottom")
        if add.button("New dataset", icon=":material/add:", width="stretch"):
            state.edit_dataset = None
            state.editing = None
            state.restore_members = False
            _restore_builder(None)
            target = None
        selected = menu.selectbox("Manage dataset", list(choices), index=None, key="edit_dataset",
                                  placeholder="New dataset · choose a file or folder below")
    else:
        selected = None
    if target in choices or selected != state.get("editing"):
        state.editing = selected
        _restore_builder(choices.get(selected))
        state.restore_members = selected is not None
    return choices.get(selected), saved.get(selected)


def dataset_name(location, editing, sources):
    """Suggest a name from the selected folder or file. Keep edits across widget reruns."""
    state = st.session_state
    path = Path(location).expanduser().absolute() if location else None
    current = str(path) if path else ""
    if state.get("dataset_location") != current:
        for key in list(state):
            if key.startswith("bulk_"):
                state.pop(key, None)
        state.dataset_location = current
        state.dataset_name = (path.stem if path.is_file() else path.name) if path else ""
        state.restore_members = False
        state.dataset_imports = {}
        state.source_descriptions = {}
        state.direct_paths = set()
        state.skipped_paths = set()
        state.grid_revision = state.get("grid_revision", 0) + 1
    if editing and state.pop("restore_members", False):
        members = {row["path"] for row in editing.members}
        state.skipped_paths = {row["path"] for row in sources} - members
        missing = members - {row["path"] for row in sources}
        if missing:
            st.warning(f"{len(missing)} saved sources are unavailable. Updating will remove them from this dataset.")
        if state.skipped_paths:
            st.caption("Other files in this folder start unchecked. Include them to extend the dataset.")
    state.setdefault("dataset_name", state.get("last_dataset_name", ""))
    name = st.text_input("Dataset name", key="dataset_name", max_chars=100,
                         placeholder="For example, MAS 610 reporting",
                         help="Only the files checked in the grid belong to this dataset.").strip()
    state.last_dataset_name = name
    return name


def dataset_actions(ds: Dataset, saved: Dataset | None, pending: bool) -> bool:
    """Save membership without embedding, including for live tables and existing indexes."""
    state = st.session_state
    update = bool(saved and ds.name == saved.name and ds.location == saved.location)
    state.dataset_draft = None if saved == ds else ds
    if saved == ds:
        state.active_dataset = ds.name
    elif ds.name:
        state.active_dataset = None
    try:
        ds.validate()
    except ValueError as error:
        st.warning(str(error))
        return False
    if saved and ds.name == saved.name and not update:
        st.warning("Use a different dataset name for the new location.")
        return False
    if saved == ds:
        st.caption("Dataset saved. Only the listed members will be searched.")
        return True
    if st.button("Update dataset" if update else "Save dataset", icon=":material/save:"):
        if save_selection(ds, update):
            st.rerun()
    if pending:
        st.caption("Indexing also saves this selection. Pending files stay marked until their indexes are ready.")
    return True


def save_selection(ds: Dataset, update: bool) -> bool:
    try:
        ds.save(update=update)
    except (OSError, ValueError) as error:
        st.error(f"Could not save this dataset. {error}")
        return False
    state = st.session_state
    state.dataset_draft = None
    state.active_dataset = state.open_dataset = ds.name
    state.dataset_notice = f"Saved {ds.name} with {len(ds.members)} sources."
    return True


def select_dataset():
    """Choose a single question scope. Legacy indexes work without a conversion or rebuild."""
    state = st.session_state
    saved, choices = _catalog()
    draft = state.get("dataset_draft")
    if not choices and not draft:
        default = Path(os.getenv("RAG_SOURCE_PATH", "")).expanduser()
        if default.is_file():
            rows = discover_sources(str(default))[0]
            attach_imports(rows)
            if rows:
                draft = Dataset.capture(default.stem, str(default), rows, configured(True),
                                        ["fixed+metadata"], os.getenv("RAG_VECTOR_BACKEND", "memory"))
    if draft and draft.name:
        label = f"{draft.name} · unsaved selection"
        while label in choices:
            label += " *"
        choices[label] = draft
    spaces = {f"Workspace · {name}": space for name, space in open_workspaces().items()}
    choices = {**spaces, **choices}
    if not choices:
        return None
    if state.get("ask_dataset") not in choices:
        previous = state.get("active_dataset")
        state.ask_dataset = previous if previous in choices else (label if draft and draft.name else next(iter(choices)))
    selected = st.selectbox("Workspace or dataset", list(choices), key="ask_dataset",
                            help="A workspace searches all its datasets together. Citations name the dataset.")
    ds = choices[selected]
    count = len(ds.members)
    inside = f"{len(ds.parts)} datasets · " if isinstance(ds, Workspace) else ""
    st.caption(f"{inside}{count:,} file" + ("s" if count != 1 else ""))
    state.active_dataset = selected
    if ds is not draft and not isinstance(ds, Workspace):
        state.open_dataset = selected
    else:
        state.pop("open_dataset", None)
    if state.get("question_scope") != (selected, ds):
        clear_filters()
        for key in ("result", "collection", "collection_key", "vector_pool", "dataset_question", "last_question",
                    "destination_widget", "search_method", "ask_profile", "review", "hosted_approval"):
            state.pop(key, None)
        state.vector_destination = ds.backend
        if ds.model in EMBEDDERS and "next_encoder" not in state:
            state.index_model = ds.model
        state.question_scope = (selected, ds)
    return ds
