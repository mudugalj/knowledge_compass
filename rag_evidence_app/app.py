"""Question page. Select a dataset, review evidence, then generate an answer."""

import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import re

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_chunking import version_for
from rag_core.agent.harness import involved, route, team
from rag_core.generation import get_generator
from rag_core.lineage.explain import explain
from rag_core.workspaces import results_limit
from rag_core.lineage.trace import LEVELS, tables as lineage_tables, trace
from rag_core.spec import write_spec
from rag_core.index_cache import Status
from rag_core.evidence import judge_applicable
from rag_core.evaluation import dataset_scope, evidence_key
from rag_core.catalog import ONLINE, audit_model
from rag_core.connectors.capabilities import is_document, needs_import
from rag_core.local_models import configured, disk_mode, model_name, ready
from rag_core.datasets import index_dir, resolve_sources, compatible_model, saved_datasets
from rag_core.tables.families import DATASET as FAMILY_DATASET
from rag_core.tables.storage import checksum
from rag_core.tables.xsd import is_schema
from rag_evidence_app.agent_panel import agent_search
from rag_evidence_app.graph_view import show_graph
from rag_evidence_app.lineage_view import show_trace
from rag_evidence_app.model_controls import answer_picker, settings
from rag_core.judging import LLMAsJudge
from rag_core.observability import append_jsonl
from rag_core.secrets import load_local_env
from rag_evidence_app.csv_controls import csv_controls
from rag_evidence_app.index_controls import monitor_job
from rag_evidence_app.dataset_controls import select_dataset
from rag_evidence_app.browser import require_local_session
from rag_evidence_app.citations import format_answer
from rag_evidence_app.collection import RAGCollection
from rag_evidence_app.history import RUN_LOG
from rag_evidence_app.results import show_result
from rag_evidence_app.workspace import workspace
from rag_evidence_app.review import review_search
from rag_evidence_app.metrics import run_metrics

load_local_env()
state = st.session_state


def collection_for(sources, method, model, backend, think, encoder):
    """Keep the search matrix warm in this session. Recheck files before each search."""
    key = (state.active_dataset, sources, method, model, backend, encoder, think)
    if state.get("collection_key") != key:
        state.collection = RAGCollection(sources, method, encoder, model,
                                         cache_dir=index_dir(), vector_backend=backend, think=think,
                                         scope=str(state.active_dataset or ""))
        state.collection_key = key
    return state.collection


def judge_answer(judge, question, answer, evidence, images):
    try:
        with st.spinner(f"{model_name(judge)} is checking the answer against the supplied evidence…"):
            return LLMAsJudge(judge).evaluate(question, answer, evidence, images)
    except Exception as exc:
        st.warning(f"Judge unavailable ({type(exc).__name__}). Keeping the answer without a score.")
        return None


def save_run(record):
    try:
        append_jsonl(RUN_LOG, record)

    except Exception as exc:
        st.warning(f"Could not finish saving run history ({type(exc).__name__}).")


def clear_question():
    for key in ("review", "result", "last_question", "dataset_question"):
        state.pop(key, None)


def main():
    st.set_page_config(page_title="Knowledge Compass · Ask", page_icon="🔎", layout="wide",
                       initial_sidebar_state="collapsed")
    require_local_session()
    workspace("Ask")
    st.title("Ask your sources")
    monitor_job()

    panel = st.container(border=True, key="dataset_panel")
    with panel:
        ds = select_dataset()
    if ds is None:
        with st.container(border=True, key="welcome"):
            st.subheader("Create your first dataset")
            st.write("Paste the path of a folder. Documents and data files are made searchable together.")
            st.page_link("pages/0_Sources.py", label="Add your files", icon=":material/add:")
        return

    scope_name = state.get("active_dataset") or ds.name
    connections = st.toggle("Show connections", value=scope_name.startswith("Workspace · "),
                            key=f"connections_{scope_name}")
    if connections:  # two panes need more than the reading width
        st.html("<style>.block-container{max-width:1600px!important}</style>")
    left, side = st.columns([1.15, 1], gap="medium") if connections else (st.container(), None)
    with left:
        ask_panel(ds, side, scope_name)


def ask_panel(ds, side, scope_name):
    members = resolve_sources(ds)
    sources = [s for s in members if not s.get("issue")]
    if not sources or any(src.get("issue") or needs_import(src) for src in members):
        st.info("This dataset is not ready. Rebuild it from Sources.")
        st.page_link("pages/0_Sources.py", label="Open Sources")
        return
    # Every question is Q&A; agents take on anything further, such as writing a specification.
    profile = "document"
    method, backend = ds.methods[0], ds.backend
    has_schema = any(map(is_schema, sources))
    family_data = any(s.get("binding", {}).get("family_catalog") for s in sources)
    chosen = results_limit(scope_name.removeprefix("Workspace · "))  # set on Datasets & models
    limit = chosen or (8 if has_schema else 5)
    if any(is_document(s) for s in sources) and len(ds.methods) > 1:
        method = st.selectbox("Search one index method", ds.methods, key="search_method")
    if has_schema and not family_data and FAMILY_DATASET in saved_datasets():
        st.caption("This dataset counts XSD types. Switch to the family mapping for business dimensions.")
        st.button("Open MAS610 product families", on_click=state.update, kwargs={"ask_dataset": FAMILY_DATASET})
    state.rag_chunking_strategy = method
    if any(is_document(s) for s in sources) and not compatible_model(ds):
        st.warning("This dataset uses a different embedding runtime. Choose its original runtime or index it with your current model.")
        return
    # One question box, chat style: the text on top, then models and actions in a single row.
    above = st.container()  # table lookups, when the data has them
    panel = st.container(border=True, key="question_panel")
    with panel:
        text_at = st.container()
        answer_at, judge_at, clear_at, ask_at = st.columns([1.5, 1.5, .8, 1], vertical_alignment="center")
        below = st.container()
    usable = answer_picker((answer_at, judge_at, below), scope_name)
    model, think, images, judge = settings()
    images = images and any(s["connector"] == "pdf_images" for s in sources)
    if not ready(model) or (judge and not ready(judge)):
        st.warning("A selected model is unavailable. Choose another model above.")
    collection = collection_for(sources, method, model, backend, think, ds.model)
    statuses = {}
    for source, pipeline in collection.pipelines:
        status = pipeline.inspect_index(summary_only=True)
        statuses[source["path"]] = (status.value, pipeline.index_stats.get("chunk_count"))
    if any(s.get("issue") for s in members) or any(status != Status.READY for status, _ in statuses.values()):
        st.warning("Some dataset members need attention. Review them in Manage indexes before asking a question.")
        return

    pool = state.setdefault("vector_pool", {})
    snapshots = tuple(p.snapshot for _, p in collection.pipelines)
    live_versions = tuple((s["path"], checksum(Path(s["path"])),
                           s.get("binding", {}).get("import_id"), tuple(s.get("binding", {}).get("links", ())))
                          for s in collection.tables)
    native_versions = tuple((s["path"], checksum(Path(s["path"]))) for s, _ in collection.native
                            if s["connector"] != "mysql")
    scope = (state.active_dataset, method, ds.model, snapshots, live_versions, native_versions)
    agent, assistants = team(scope_name)
    lineage = lineage_tables(collection)
    if side:
        with side:
            show_graph(scope_name.removeprefix("Workspace · "), collection, agent, assistants, scope)
    with above:
        plans = csv_controls(collection.tables, state.active_dataset)
    with text_at:
        hint = ("Ask about a record using exact values, such as report=A1 cell=C4…"
                if collection.tables else "What would you like to know about these documents?")
        if has_schema:
            hint = 'Which reporting dimensions use "Loans and Advances"? Or filter by element=element.'
        if family_data:
            hint = "Show the count of reporting dimensions for each product family."
        state.setdefault("dataset_question", state.get("last_question", ""))
        question = st.text_area("Question", placeholder=hint, height=95, key="dataset_question",
                                label_visibility="collapsed").strip()
        state.last_question = question
        lead = agent or (assistants[0] if assistants else None)
        # Agents are not picked by hand: the question decides which of the workspace's agents take part.
        use_agent = bool(lead)
        if use_agent:
            st.caption("Agents join in as your question needs them.")
        way = route(question, agent, assistants, (c["cell_id"] for c in lineage["lineage_cells"])) if use_agent else None
        tracing = bool(way and way.lineage)
        writing = bool(way and way.spec)
        use_agent = use_agent and (tracing or writing or bool(agent) or bool(way.invoked))
        if use_agent and (not tracing or way.ask_primary) and not writing and (model in ONLINE or judge in ONLINE):
            st.caption("The agent sends your question, table names with sample values, the glossary and the "
                       "retrieved evidence to Anthropic, with no review step first.")
        if not judge_applicable(profile, question):
            judge = None
        clear_at.button("Clear", on_click=clear_question, width="stretch")
        submitted = ask_at.button("Ask" if use_agent else "Find evidence", type="primary",
                                icon=":material/smart_toy:" if use_agent else ":material/search:", width="stretch",
                                disabled=not tracing and not (usable and ready(model)))
    if submitted and not question:
        st.info("Enter a question first.")
        return
    request = (scope, profile, model, think, backend, question, images, limit, judge, plans, use_agent)
    if submitted and question:
        state.asked = (scope, question)
    if use_agent and state.get("asked") == (scope, question):
        st.markdown(f":material/smart_toy: **Agents involved:** {involved(way, agent)}")
    if use_agent and way.spec:
        show_spec(way.spec, agent, question, scope, submitted, collection, model if usable else None)
        return
    if tracing:
        show_lineage(way.lineage, agent, question, lineage, scope, submitted, collection, model if usable else None)
        if not way.ask_primary:
            return
        if way.question != question:
            st.caption(f"{agent.name} answers this part: {way.question}")
            question = way.question
            request = (*request, question)
    if not usable:
        return  # never fall back to the previously selected model
    if use_agent:
        review = agent_search(collection, agent, question, submitted, request, way.invoked,
                              way.ask_primary, chosen or 6)
    else:
        review = review_search(collection, question, limit, plans, request, pool, submitted, images,
                               online=model in ONLINE or judge in ONLINE)
    if not review:
        return
    signature, filters, evidence, generate = review
    if generate:
        state.pop("result", None)
        with st.spinner("Preparing the answer…"):
            result = collection.answer(question, evidence, include_images=images, profile=profile)
        answer, pages = result["answer"], result["page_images"]
        if not judge_applicable(profile, question, result["status"]):
            judge = None
        _, cited, unknown = format_answer(answer, evidence)
        judgment = judge_answer(judge, question, answer, evidence, pages) if judge else None
        base, *addons = method.split("+")
        record = {
            "dataset": scope_name if scope_name.startswith("Workspace · ") else ds.name,
            "dataset_scope": dataset_scope(ds),
            "retrieved_locations": list(dict.fromkeys(evidence_key(row) for row in
                                                      (evidence if use_agent else state.review[1]))),
            "agent": {"name": agent.name if agent else None, "steps": state.agent_run[2]} if use_agent else None,
            "matched_citations": sorted(cited),
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "sources": [{k: v for k, v in source.items() if k != "binding"} for source in sources],
            "profile": profile, "status": result["status"], "claims": result["claims"],
            "question": question, "rag_version": 20, "revision": "20.9", "think": think,
            "connectors": sorted({"sql_table" if s.get("binding") else s["connector"] for s in sources}),
            "chunking_strategy": method if collection.pipelines else None,
            "base_chunking_strategy": base if collection.pipelines else None,
            "chunking_addons": addons if collection.pipelines else [],
            "chunking_version": version_for(method) if collection.pipelines else None,
            "vector_backend": backend if collection.pipelines else None,
            "csv_queries": None if plans is None else {k: asdict(v) for k, v in plans.items()},
            "filters": asdict(filters), "eligible_count": collection.eligible_count,
            "inference": "online" if model in ONLINE else "disk" if disk_mode() else "ollama",
            "answer_model": audit_model(model) if result["status"] != "calculated" else "Direct table",
            "embedding_model": ds.model if collection.pipelines else None,
            "judge_model": audit_model(judge) if judge else None, "judge": judgment, "answer": answer,
            "citation_locations_detected": sorted(cited | unknown),
            "citations_not_retrieved": sorted(unknown), "image_locations": [key for key, _ in pages],
            "evidence": [evidence_record(rank, row) for rank, row in enumerate(evidence, 1)],
        }
        save_run(record)
        state.result = (signature, record, dict(pages))
    if "result" in state and state.result[0] == signature:
        show_result(*state.result[1:])
        st.html('<div class="rag-target" id="answer-metrics"></div>')
        with st.expander("Quality metrics (needs a reference question)"):
            run_metrics(state.result[1])


def show_lineage(helper, lead, question, lineage, scope, submitted, collection, model):
    """The lineage assistant: find the cell, read its SQL, then have a model explain the logic."""
    key = (scope, question, model)
    if submitted:
        result = trace(question, lineage, helper.options.get("synonyms"), helper.options.get("levels") or LEVELS)
        if result["kind"] == "trace" and result["levels"] and model:
            # Real queries stay on this machine unless the agent says otherwise.
            local = model not in ONLINE or helper.options.get("allow_online")
            name = model if local else configured(False)
            try:
                writer = collection.generator if name == model else get_generator("auto", name)
                with st.spinner(f"{helper.name} is explaining the logic…"):
                    result["explanation"] = explain(question, result, writer.complete)
                result["model"] = model_name(name)
            except Exception as exc:  # the trace itself does not depend on the model
                result["explain_error"] = f"{type(exc).__name__}: {exc}"[:200]
        state.trace = (key, result)
    if state.get("trace", (None,))[0] == key:
        show_trace(state.trace[1])


def show_spec(helper, lead, question, scope, submitted, collection, model):
    """The spec writer: the whole document is built section by section, then offered as a file."""
    key = (scope, question, model, helper.instructions, repr(helper.options))  # an edited agent writes afresh
    if submitted:
        state.pop("spec", None)
        if not model:
            st.warning("Choose an answer model to write the narrative.")
            return
        local = model not in ONLINE or helper.options.get("allow_online")  # the SQL goes into the prompt
        name = model if local else configured(False)
        try:
            writer = collection.generator if name == model else get_generator("auto", name)
            with st.status(f"{helper.name} is writing…", expanded=True) as status:
                result = write_spec(question, collection, {**helper.options, "guidance": helper.instructions},
                                    writer.complete, status.write)
                status.update(label=f"Written by {model_name(name)}", state="complete", expanded=False)
        except Exception as exc:
            st.error(f"The specification could not be written. {type(exc).__name__}: {exc}"[:300])
            return
        state.spec = (key, result)
    if state.get("spec", (None,))[0] == key:
        result = state.spec[1]
        with st.container(border=True, key="trace_panel"):
            st.download_button("Download Markdown", result["markdown"], icon=":material/download:", type="primary",
                               file_name=re.sub(r"\W+", "-", result["term"].casefold()).strip("-") + "-spec.md",
                               mime="text/markdown", on_click="ignore")
            st.markdown(result["markdown"])


def evidence_record(rank, row):
    """Keep the audit trail readable. The full embedding belongs in the index."""
    fields = ("native_locator", "evidence_id", "revision", "page", "location", "source_file", "source_connector", "chunk", "chunk_id",
              "chunking_strategy", "chunking_version", "parent_id", "parent_text", "heading_path",
              "metadata", "text", "topic_similarity", "partial_page")
    return {**{key: row.get(key) for key in fields}, "rank": rank, "semantic_score": row["semantic"],
            "lexical_score": row["lexical"], "acronym_score": row["acronym"], "hybrid_score": row["score"]}


try:
    main()
except (OSError, RuntimeError, ValueError, ImportError) as exc:
    st.error(f"Local search could not finish. {exc}")
