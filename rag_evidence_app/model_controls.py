"""Keep the index model consistent across pages. Answer models are interchangeable."""

import os

import streamlit as st

from rag_core.catalog import CONFIG, ONLINE, candidates, supports_images, authorize
from rag_core.local_models import (
    ANSWERS, EMBEDDERS, configured, disk_mode, model_name, model_path, ready,
)


def model_status(key, catalog):
    spec = catalog[key]
    if ready(key):
        st.caption(f":green-badge[On disk]  {spec.description}")
    else:
        st.warning("This model needs files. Complete the download or select another model.")
        st.text(str(model_path(key)))


def embedding_picker():
    if not disk_mode():
        return configured(True)
    state = st.session_state
    default = state.get("index_model", configured(True))
    model = st.selectbox("Embedding model", list(EMBEDDERS), index=list(EMBEDDERS).index(default),
                         format_func=model_name, key="embedding_picker",
                         help="Changing this selection uses a separate index.")
    state.index_model = model
    model_status(model, EMBEDDERS)
    st.caption("Each model keeps its own index. Switching back reuses your saved vectors.")
    return model


def answer_picker():
    """Choose the answer and judge models. Return False if the choice cannot be used."""
    state = st.session_state
    last_model, last_think, last_images, last_judge = settings()
    if disk_mode():
        choices = candidates("answer")
        default = last_model
        if default not in choices:
            default = configured(False)
    else:
        choices = list(dict.fromkeys([configured(False), *CONFIG["ollama"]["answers"], *ONLINE]))
        default = last_model if last_model in choices else choices[0]

    with st.container(key="answer_settings", border=True):
        left, right = st.columns([1, 1.25], gap="medium")
        with left:
            model = st.selectbox("Answer model", choices, index=choices.index(default),
                                 format_func=label, key="rag_answer_model")
            if model in ONLINE:
                st.caption(":orange-badge[Online]  Anthropic · API")
            elif disk_mode():
                model_status(model, ANSWERS)
            else:
                st.caption("Ollama · local server")
        with right:
            options = ["none", *candidates("judge")]
            judge = st.selectbox("Judge model", options, key="judge_choice", format_func=label,
                                 index=options.index(last_judge) if last_judge in options else 0)
            if judge == model:
                st.caption("Self-evaluation uses the same model as the answer.")
            elif judge != "none":
                st.caption("Rates accuracy, grounding and citation support for Q&A. Drafts and specifications skip judging.")
            else:
                st.caption("Skip evaluation for this answer.")
        think, images = None, False
        with st.container(horizontal=True, vertical_alignment="center", gap="large"):
            if model.removeprefix("disk:").lower().startswith("qwen3"):
                modes = {"Model default": None, "/no_think": False, "/think": True}
                choice = st.radio("Qwen thinking", list(modes), key="qwen_mode", horizontal=True,
                                  index=list(modes.values()).index(last_think), width="content",
                                  help="/no_think is faster for direct lookups. /think allows more time "
                                       "for multi-step questions.")
                think = modes[choice]
            if supports_images(model):
                images = st.checkbox("Include up to three retrieved PDF page images", value=last_images)
        hosted = [role for key, role in [(model, "answer"), (judge, "judge")] if key in ONLINE]
        if hosted:
            st.caption("Online " + " and ".join(hosted) + " selected. Anthropic receives your question, "
                       "selected evidence and any attached images. An online judge also receives the answer.")
    if images and judge != "none" and not supports_images(judge):
        st.warning("Select a judge that supports images, turn off judging or remove the page images.")
        return False
    if judge != "none" and not ready(judge):
        st.warning("The selected judge is missing local files. Choose a different model or No judge.")
        return False
    online = []
    for key, role in [(model, "answer"), (judge, "judge")]:
        if key in ONLINE:
            online.append(role)
            try:
                authorize(key, role)
            except ValueError as error:
                st.warning(str(error))
                return False
    if online:
        if not os.getenv("ANTHROPIC_API_KEY"):
            st.warning("Set ANTHROPIC_API_KEY in your .env file to use an online model.")
            return False
    state.answer_settings = model, think, images, None if judge == "none" else judge
    return True


def settings():
    default = configured(False)
    return st.session_state.get("answer_settings", (default, False, False, None))


def label(key):
    if key == "none":
        return "No judge"
    return ("Online · " if key in ONLINE else "Offline · ") + model_name(key)
