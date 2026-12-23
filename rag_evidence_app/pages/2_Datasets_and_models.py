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
from rag_core.secrets import load_local_env
from rag_evidence_app.browser import require_local_session
from rag_evidence_app.index_admin import index_admin
from rag_evidence_app.index_controls import monitor_job
from rag_evidence_app.model_controls import answer_picker, embedding_picker, settings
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

st.subheader("Model choices")
st.caption("Valid choices apply immediately for this session. A new session starts with local defaults.")
answer_picker()
model, _, _, judge = settings()
st.caption(f"Active answer model · {model_name(model)}   /   Judge · {model_name(judge) if judge else 'Off'}")
with st.container(border=True, key="index_settings"):
    prior = state.get("index_model")
    encoder = embedding_picker()
    if prior and prior != encoder:
        state.next_encoder = encoder
    st.caption("This choice applies when building indexes. Saved datasets keep their original encoder for questions.")

st.subheader("Dataset library")
saved = saved_datasets()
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

