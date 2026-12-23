"""Single local control page for model choices and explicit dataset removal."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_core.dataset_removal import delete_dataset, plan_removal
from rag_core.datasets import existing_indexes, saved_datasets
from rag_core.connectors.capabilities import is_document
from rag_core.index_cache import digest
from rag_core.local_models import model_name
from rag_core.workspaces import (MAX_RESULTS, delete_workspace, results_limit, save_results_limit, save_workspace,
                                 saved_workspaces)
from rag_core.secrets import load_local_env
from rag_evidence_app.browser import require_local_session
from rag_evidence_app.index_admin import index_admin
from rag_evidence_app.index_controls import monitor_job
from rag_evidence_app.model_controls import embedding_picker
from rag_evidence_app.workspace import workspace

load_local_env()
st.set_page_config(page_title="Datasets & models", page_icon="⚙️", layout="wide")
require_local_session()
workspace("Datasets & models")
st.title("Datasets & models")
state = st.session_state
monitor_job()

if "removal_notice" in state:
    st.success(state.pop("removal_notice"))

st.subheader("Embedding model")
st.caption("Choose the answer and judge models on the Ask page.")
with st.container(border=True, key="index_settings"):
    prior = state.get("index_model")
    encoder = embedding_picker()
    if prior and prior != encoder:
        state.next_encoder = encoder
    st.caption("This choice applies when building indexes. Saved datasets keep their original encoder for questions.")

saved = saved_datasets()
st.subheader("Workspaces")
st.caption("Group datasets so one question searches all of them. Indexes are reused.")
spaces = saved_workspaces()
with st.container(border=True, key="workspaces"):
    if spaces:
        st.dataframe([{"Workspace": name, "Datasets": ", ".join(p if p in saved else f"{p} (missing)" for p in parts)}
                      for name, parts in spaces.items()], hide_index=True, width="stretch")
    edit = st.selectbox("Edit workspace", list(spaces), index=None, placeholder="New workspace", key="workspace_edit")
    title = st.text_input("Workspace name", value=edit or "", key=f"workspace_name_{edit}", max_chars=100)
    members = st.multiselect("Datasets in this workspace", list(saved), key=f"workspace_parts_{edit}",
                             default=[p for p in spaces.get(edit, []) if p in saved])
    limit = st.number_input("Results to retrieve per question", 2, MAX_RESULTS, results_limit(edit or "") or 6,
                            key=f"workspace_limit_{edit}", help="More passages give fuller answers and take longer.")
    with st.container(horizontal=True):
        if st.button("Save workspace", icon=":material/save:", key="workspace_save"):
            try:
                save_workspace(title, members)
                save_results_limit(title.strip(), limit)
            except (OSError, ValueError) as error:
                st.warning(str(error))
            else:
                state.removal_notice = f"Saved workspace {title.strip()}. Choose it on the Ask page."
                st.rerun()
        if edit and st.button("Delete workspace", icon=":material/delete:", key="workspace_delete"):
            delete_workspace(edit)
            state.removal_notice = f"Deleted workspace {edit}. Its datasets are unchanged."
            st.rerun()

st.subheader("Dataset library")
choices = {**saved, **existing_indexes(saved)}
if not choices:
    st.info("Create your first dataset on the Sources page.")
    st.stop()

st.dataframe([{"Dataset": name, "Sources": len(ds.members),
               "Embedding model": model_name(ds.model) if any(is_document(m) and not m.get("import_id") for m in ds.members) else "—",
               "Methods": ", ".join(ds.methods) if any(is_document(m) and not m.get("import_id") for m in ds.members) else "—", "Type": "Saved" if name in saved else "Existing index"}
              for name, ds in choices.items()], hide_index=True, width="stretch")
st.subheader("Index maintenance")
st.caption("Check that each file's index is current, refresh what changed, rewrite or clear filter metadata. "
           "New datasets are built on the Sources page.")
fixable = [n for n in saved]
if fixable:
    pick = st.selectbox("Dataset", fixable, index=None, placeholder="Choose a dataset to check", key="admin_dataset")
    if pick:
        count = st.number_input("Results to retrieve per question", 2, MAX_RESULTS, results_limit(pick) or 6,
                                key=f"dataset_limit_{pick}")
        if st.button("Save retrieval setting", icon=":material/save:", key="dataset_limit_save"):
            save_results_limit(pick, count)
            st.success(f"{pick} now retrieves {count} results per question.")
        index_admin(pick, saved[pick])
else:
    st.caption("Existing indexes without a saved dataset can be deleted below.")
with st.expander("Delete a dataset and its embeddings"):
    name = st.selectbox("Dataset to delete", list(choices), index=None, placeholder="Choose a dataset to review")
    if name:
        try:
            plan = plan_removal(name)
        except (ValueError, OSError) as error:
            st.warning(str(error))
            st.stop()
        st.text(f"{name}  ·  {len(plan.dataset.members)} sources")
        st.warning(f"This removes {len(plan.exclusive)} saved indexes and their associated Chroma collections. "
                   f"{plan.shared} shared indexes will be kept. Original files, imported tables and run history stay on disk.")
        for row in plan.dataset.members:
            st.text(row["label"])
        identifier = digest(repr(plan))
        confirmed = st.checkbox("I understand this will delete the dataset and its unshared embeddings.",
                                key=f"delete_confirm_{identifier}")
        if st.button("Delete dataset and embeddings", disabled=not confirmed, icon=":material/delete:",
                     key=f"delete_action_{identifier}") and confirmed:
            try:
                delete_dataset(plan)
            except Exception as error:
                st.error(f"Deletion could not finish ({type(error).__name__}). Refresh and review the index files.")
            else:
                # Drop cached passages, vectors, question state and any unsaved copies of this selection.
                keep = {"answer_settings", "index_model"}
                for key in list(state):
                    if key not in keep:
                        state.pop(key, None)
                state.removal_notice = f"Deleted {name}. Kept {plan.shared} shared indexes."
                st.rerun()

