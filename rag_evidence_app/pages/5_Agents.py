"""Create agents and attach them to workspaces. An agent is a small JSON file: tools, keywords and instructions."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_core.agent.harness import ROLES, TOOLS, load_agents, relevant_tools, save_agent
from rag_core.datasets import resolve_sources, saved_datasets
from rag_core.secrets import load_local_env
from rag_core.spec import ITEMS, LOGIC_GROUPS, PARTS, format_sections, parse_sections
from rag_core.workspaces import open_workspaces, saved_workspaces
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

turn = state.get("agent_form", 0)
# Names match without regard to case, so a workspace and its dataset of the same name appear once.
seen: dict[str, str] = {}
for n in [*saved_workspaces(), *saved_datasets()]:  # workspaces first
    seen.setdefault(n.casefold(), n)
everywhere = list(seen.values())
opened = str(state.get("active_dataset") or "").removeprefix("Workspace · ").casefold()
start = next((i for i, n in enumerate(everywhere) if n.casefold() == opened), 0)
place = st.selectbox("Workspace or dataset", everywhere, index=start, key="agent_place") if everywhere else None
agents = {a.name: a for a in load_agents()
          if place and place.casefold() in {t.casefold() for t in a.targets}}
if agents:
    st.dataframe([{"Agent": a.name, "Role": a.role, "Attached to": ", ".join(a.targets), "Tools": ", ".join(a.tools),
                   "Keywords": ", ".join(a.keywords)} for a in agents.values()], hide_index=True, width="stretch")
else:
    st.info(f"No agent is attached to {place} yet. Create one below." if place
            else "Build a dataset on Sources first, then attach an agent to it.")

with st.container(border=True, key="review_panel"):
    chosen = st.selectbox("Edit agent", list(agents), index=None, placeholder="New agent",
                          key=f"agent_edit_{turn}_{place}")
    now = agents.get(chosen)
    tag = f"{chosen or f'new_{place}'}_{turn}"
    name = st.text_input("Name", value=now.name if now else "", key=f"agent_name_{tag}", max_chars=60)
    role = st.radio("Role", ROLES, index=ROLES.index(now.role) if now and now.role in ROLES else 1,
                    format_func=ABOUT.get, key=f"agent_role_{tag}")
    missing = [t for t in (now.targets if now else []) if t.casefold() not in seen]
    places = [*everywhere, *missing]
    attached = [p for p in places if p.casefold() in {t.casefold() for t in (now.targets if now else [place or ''])}]
    targets = st.multiselect("Attach to workspace or dataset", places, default=attached, key=f"agent_targets_{tag}")
    spaces, sets = open_workspaces(), saved_datasets()
    data = {**{n.casefold(): d for n, d in sets.items()}, **{n.casefold(): d for n, d in spaces.items()}}
    fits = set()
    for target in targets:
        if found := data.get(target.casefold()):
            fits.update(relevant_tools(resolve_sources(found)))
    kept = list(now.tools) if now else []  # never drop a saved tool without the person seeing it
    offered = [t for t in TOOLS if t in fits or t in kept]
    tools = st.multiselect("Tools", offered, default=kept, key=f"agent_tools_{tag}",
                           help="Only tools that have data to work on in the chosen workspace are listed.")
    if unused := [t for t in tools if t not in fits]:
        st.warning(f"Nothing in the chosen data for {', '.join(unused)}. Remove it or attach other data.")
    for tool in tools:
        st.caption(f"**{tool}** · {TOOLS[tool]}")
    words = st.text_input("Keywords, separated by commas", value=", ".join(now.keywords) if now else "",
                          key=f"agent_words_{tag}", help="Whole words or phrases. Case is ignored.")
    options = dict(now.options) if now else {}
    if "write_spec" in tools:
        st.markdown("**What the specification contains**")
        include = st.multiselect("Parts built from the tables and lineage", list(PARTS),
                                 default=[x for x in options.get("include", PARTS) if x in PARTS],
                                 format_func=lambda k: PARTS[k].lstrip("# "), key=f"agent_include_{tag}")
        narrative = st.text_area("Written sections, one per line: heading | searches ; separated | what to write",
                                 value=format_sections(options), height=130, key=f"agent_sections_{tag}",
                                 help="{t} stands for the term asked about. Add a line to widen the specification.")
        left, right = st.columns(2)
        line_items = left.number_input("Line items listed per report", 1, 200, int(options.get("line_items", ITEMS)),
                                       key=f"agent_items_{tag}")
        patterns = right.number_input("Lineage patterns shown in detail", 1, 30,
                                      int(options.get("logic_patterns", LOGIC_GROUPS)), key=f"agent_patterns_{tag}")
        words_for = st.text_area("Business words for lineage product codes, one per line: words = CODE",
                                 value="\n".join(f"{k} = {v}" for k, v in options.get("synonyms", {}).items()),
                                 height=80, key=f"agent_synonyms_{tag}")
        st.caption("The routing instructions below are also given to the model as writing guidance.")
    description = st.text_input("Description", value=now.description if now else "", key=f"agent_about_{tag}")
    instructions = st.text_area("Routing instructions for the model", value=now.instructions if now else "",
                                key=f"agent_rules_{tag}", height=120)
    with st.container(horizontal=True):
        if st.button("Save agent", icon=":material/save:", type="primary"):
            problem = ""
            if "write_spec" in tools:
                try:
                    pairs = [line.partition("=") for line in words_for.splitlines() if line.strip()]
                    if any(not sep or not k.strip() or not v.strip() for k, sep, v in pairs):
                        raise ValueError("Write each business word as: words = CODE.")
                    options.update(include=include, sections=parse_sections(narrative), line_items=line_items,
                                   logic_patterns=patterns, synonyms={k.strip().casefold(): v.strip() for k, _, v in pairs})
                except ValueError as error:
                    problem = str(error)
            definition = {"name": name, "role": role, "targets": targets, "tools": tools,
                          "keywords": [w.strip() for w in words.split(",") if w.strip()],
                          "description": description,
                          "instructions": [line for line in instructions.splitlines() if line.strip()],
                          "options": options}
            try:
                if problem:
                    raise ValueError(problem)
                save_agent(definition, now.path if now else "")
            except (OSError, ValueError) as error:
                st.warning(str(error))
            else:
                state.agent_notice = f"Saved {name.strip()}. It applies to the next question."
                state.agent_form = state.get("agent_form", 0) + 1  # new widget keys, so an empty form
                st.rerun()
        if now and st.button("Delete agent", icon=":material/delete:"):
            Path(now.path).unlink(missing_ok=True)
            state.agent_notice = f"Deleted {now.name}. Workspaces and data are unchanged."
            st.rerun()
