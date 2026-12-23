"""Create agents and attach them to workspaces. An agent is a small JSON file: tools, keywords and instructions."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_core.agent.harness import ROLES, TOOLS, load_agents, save_agent
from rag_core.datasets import saved_datasets
from rag_core.secrets import load_local_env
from rag_core.workspaces import saved_workspaces
from rag_evidence_app.browser import require_local_session
from rag_evidence_app.workspace import workspace

ABOUT = {"primary": "Primary · answers questions for the workspace",
         "assistant": "Assistant · invoked by the primary agent on its keywords"}

load_local_env()
st.set_page_config(page_title="Agents", layout="wide", initial_sidebar_state="collapsed")
require_local_session()
workspace("Agents")
state = st.session_state
st.title("Agents")
st.caption("An agent is a model plus the tools you give it, attached to a workspace. All tools only read.")
if notice := state.pop("agent_notice", None):
    st.success(notice)

agents = {a.name: a for a in load_agents()}
if agents:
    st.dataframe([{"Agent": a.name, "Role": a.role, "Attached to": ", ".join(a.targets), "Tools": ", ".join(a.tools),
                   "Keywords": ", ".join(a.keywords)} for a in agents.values()], hide_index=True, width="stretch")

with st.container(border=True, key="review_panel"):
    chosen = st.selectbox("Edit agent", list(agents), index=None, placeholder="New agent", key="agent_edit")
    now = agents.get(chosen)
    tag = chosen or "new"
    name = st.text_input("Name", value=now.name if now else "", key=f"agent_name_{tag}", max_chars=60)
    role = st.radio("Role", ROLES, index=ROLES.index(now.role) if now and now.role in ROLES else 1,
                    format_func=ABOUT.get, key=f"agent_role_{tag}")
    # Names match without regard to case, so a workspace and its dataset of the same name appear once.
    names = [*(now.targets if now else []), *saved_workspaces(), *saved_datasets()]
    places = list({n.casefold(): n for n in reversed(names)}.values())[::-1]
    attached = [p for p in places if now and p.casefold() in {t.casefold() for t in now.targets}]
    targets = st.multiselect("Attach to workspace or dataset", places, default=attached, key=f"agent_targets_{tag}")
    tools = st.multiselect("Tools", list(TOOLS), default=list(now.tools) if now else [], key=f"agent_tools_{tag}")
    for tool in tools:
        st.caption(f"**{tool}** · {TOOLS[tool]}")
    words = st.text_input("Keywords, separated by commas", value=", ".join(now.keywords) if now else "",
                          key=f"agent_words_{tag}", help="Whole words or phrases. Case is ignored.")
    description = st.text_input("Description", value=now.description if now else "", key=f"agent_about_{tag}")
    instructions = st.text_area("Routing instructions for the model", value=now.instructions if now else "",
                                key=f"agent_rules_{tag}", height=120)
    with st.container(horizontal=True):
        if st.button("Save agent", icon=":material/save:", type="primary"):
            definition = {"name": name, "role": role, "targets": targets, "tools": tools,
                          "keywords": [w.strip() for w in words.split(",") if w.strip()],
                          "description": description,
                          "instructions": [line for line in instructions.splitlines() if line.strip()],
                          "options": now.options if now else {}}
            try:
                save_agent(definition, now.path if now else "")
            except (OSError, ValueError) as error:
                st.warning(str(error))
            else:
                state.agent_notice = f"Saved {name.strip()}. It applies to the next question."
                for key in [k for k in state if k.startswith("agent_") and k != "agent_notice"]:
                    state.pop(key)  # an empty form, ready for the next agent
                st.rerun()
        if now and st.button("Delete agent", icon=":material/delete:"):
            Path(now.path).unlink(missing_ok=True)
            state.agent_notice = f"Deleted {now.name}. Workspaces and data are unchanged."
            st.rerun()
