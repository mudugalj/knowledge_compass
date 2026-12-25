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


def answer_picker(slots=None, scope=None):
    """Choose the answer and judge models. Return False if the choice cannot be used.

    `slots` is (place for the answer model, place for the judge, place for notes); by default they are stacked here.
    `scope` is the dataset or workspace name: a model trained for one subject is offered only there.
    """
    state = st.session_state
    last_model, last_think, last_images, last_judge = settings()
    if disk_mode():
        choices = candidates("answer", scope)
        default = last_model
        if default not in choices:
            default = configured(False) if configured(False) in choices else choices[0]
    else:
        choices = list(dict.fromkeys([configured(False), *CONFIG["ollama"]["answers"], *ONLINE]))
        default = last_model if last_model in choices else choices[0]

    answer_at, judge_at, below = slots or (*st.columns(2), st.container())
    with answer_at:
        model = st.selectbox("Answer model", choices, index=choices.index(default), format_func=label,
                             key="rag_answer_model", label_visibility="collapsed")
    with judge_at:
        options = ["none", *candidates("judge")]
        judge = st.selectbox("Judge model", options, key="judge_choice", label_visibility="collapsed",
                             format_func=lambda k: "No judge" if k == "none" else f"Judge · {model_name(k)}",
                             index=options.index(last_judge) if last_judge in options else 0)
    with below:
        think, images = None, False
        if model.removeprefix("disk:").lower().startswith("qwen3"):
            think = True  # Qwen always reasons before answering
        if disk_mode() and model not in ONLINE and not ready(model):
            model_status(model, ANSWERS)
        if supports_images(model):
            images = st.checkbox("Include up to three retrieved PDF page images", value=last_images)
        if judge == model:
            st.caption("Self-evaluation uses the same model as the answer.")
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
