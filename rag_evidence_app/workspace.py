"""Shared Knowledge Compass navigation and appearance for every local page."""

from pathlib import Path

import streamlit as st

# Three everyday pages in the bar. Settings and help sit behind "More".
PAGES = {
    "Ask": "app.py",
    "Sources": "pages/0_Sources.py",
    "Evaluation": "pages/4_Evaluation.py",
}
MORE = {
    "Datasets & models": "pages/2_Datasets_and_models.py",
    "Agents": "pages/5_Agents.py",
    "FAQ": "pages/3_FAQ.py",
}


def _switch_theme():
    state = st.session_state
    state.kb_dark = not state.kb_dark


def workspace(active):
    state = st.session_state
    if active != "Ask":
        # Streamlit drops inactive widgets. Preserve search choices on a trip to Evaluation.
        # Consent to send evidence is deliberately excluded.
        for key in list(state):
            if key in {"ask_profile", "ask_limit", "ask_schema_limit", "search_method"} or key.startswith(("filter_", "use_hit_")):
                state[key] = state[key]
    dark = state.setdefault("kb_dark", getattr(st.context.theme, "type", None) == "dark")
    st.html(Path(__file__).with_name("workspace.css"))
    with st.container(horizontal=True, vertical_alignment="center", key="kb_top"):
        skin = "dark" if dark else "light"
        st.html(f'<div class="kb-brand kb-{skin}">Knowledge Compass</div>',
                width="content")
        for name, path in PAGES.items():
            if name == active:
                st.html(f'<span class="kb-active">{name}</span>', width="content")
            else:
                st.page_link(path, label=name)
        with st.popover("More", icon=":material/more_horiz:"):
            for name, path in MORE.items():
                if name == active:
                    st.html(f'<span class="kb-active">{name}</span>')
                else:
                    st.page_link(path, label=name)
        st.button("", on_click=_switch_theme, key="kb_theme", help="Switch light or dark theme",
                  icon=":material/light_mode:" if dark else ":material/dark_mode:")

