"""Maintain independent checklists and review claim support for the latest answer."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_core.catalog import ONLINE
from rag_core.collection import RAGCollection
from rag_core.datasets import index_dir, resolve_sources
from rag_core.evaluation import dataset_scope, draft_claims, evidence_key, references, save_reference, scores
from rag_core.evidence import judge_applicable
from rag_core.index_cache import digest
from rag_core.judging import LLMAsJudge
from rag_core.local_models import configured, model_name
from rag_core.secrets import load_local_env
from rag_evidence_app.browser import require_local_session
from rag_evidence_app.dataset_controls import _catalog
from rag_evidence_app.metrics import current_reference, save_review, show_metrics
from rag_evidence_app.model_controls import settings
from rag_evidence_app.workspace import workspace
from rag_core.policy import enabled
from rag_evidence_app.history import RUN_LOG, SCORE_XLSX, rebuild_score_workbook


def inventory(ds):
    """Offer exact locations from the whole index independently of the current search."""
    sources = resolve_sources(ds)
    if any(row.get("issue") for row in sources):
        raise ValueError("Resolve missing or changed sources in Manage indexes first.")
    collection = RAGCollection(sources, ds.methods[0], ds.model, configured(False), cache_dir=index_dir())
    entries = set()
    for src, pipeline in collection.pipelines:
        if not pipeline.load_cached_index():
            raise ValueError("Refresh changed indexes before loading the source inventory.")
        for record in pipeline.records:
            entries.add(evidence_key({**record, "source_file": src["label"]}))
    return sorted(entries)


def checklist():
    _, datasets = _catalog()
    if not datasets:
        st.info("Save a named dataset or index a source first.")
        return
    default = state.get("active_dataset")
    index = list(datasets).index(default) if default in datasets else 0
    ds = datasets[st.selectbox("Reference dataset", list(datasets), index=index)]
    scope = dataset_scope(ds)
    items = references(scope)
    chosen = st.selectbox("Reference question", list(items), index=None, key=f"ref_{scope}",
                          placeholder="Create a new reference question", format_func=lambda k: items[k]["question"])
    item = items.get(chosen, {})
    key = scope + str(chosen)
    st.caption("Define expectations from the original sources. These facts never enter search or answer generation.")
    question = st.text_input("Question to evaluate", value=item.get("question", ""), key="prompt_" + key)
    facts = st.text_area("Required facts · one per line", value="\n".join(item.get("facts", [])),
                         height=140, key="facts_" + key)
    if st.button("Load source inventory"):
        state.reference_inventory = (scope, inventory(ds))
    current, locations = state.get("reference_inventory", (None, []))
    options = list(dict.fromkeys(item.get("expected", []) + (locations if current == scope else [])))
    expected = st.multiselect("Expected evidence locations", options, default=item.get("expected", []),
                              key="expected_" + key)
    st.caption("Choose the relevant pages, sections or code symbols. Multiple chunks from one location count once.")
    extra = st.text_area("Additional locations · one per line", key="extra_" + key,
                         placeholder="guide.pdf | page=12\nbalances.csv | row=4")
    if st.button("Save reference", type="primary"):
        required = expected + [s.strip() for s in extra.splitlines() if s.strip()]
        labels = {member["label"] for member in ds.members}
        if any(s.partition(" | ")[0] not in labels or not s.partition(" | ")[2].strip() for s in required):
            st.error("Each location must have a dataset file name, the separator | and a location.")
            return
        saved = save_reference(scope, question, required, facts.splitlines())
        st.success(f"Saved {len(saved['expected'])} locations and {len(saved['facts'])} required facts locally.")
    st.caption("Questions match by dataset membership and question text. Saving the same question updates its checklist.")


def review_answer(record):
    ref = current_reference(record)
    facts = ref.get("facts", [])
    found = record["retrieved_locations"]
    st.text(f"{record['dataset']}  /  {record['question']}")
    st.write(record["answer"].replace("::", " · "))
    key = digest(record["timestamp_utc"] + ref.get("revision", ""))
    if not ref:
        st.info("No independent checklist matches this question. You can still review precision.")
    st.caption("Retrieval uses distinct locations returned before you removed any matches.")
    relevant = None
    expected = set(ref.get("expected", []))
    if expected:
        with st.expander("Expected and retrieved locations"):
            st.text("\n".join(("Matched · " if loc in expected else "Additional · ") + loc for loc in found))
    if st.checkbox("Review relevance manually", key="relevance_" + key,
                   help="Adjust retrieval precision if another source was also useful. Recall keeps the original checklist."):
        relevant = st.multiselect("Relevant retrieved locations", found,
                                  default=[loc for loc in found if loc in expected], key="relevant_" + key)
    citations = record["matched_citations"]
    unmatched = record["citations_not_retrieved"]
    st.caption(f"{len(citations)} matched citation locations · {len(unmatched)} unmatched")
    if unmatched:
        st.text("Unmatched citations · " + ", ".join(unmatched))
    evidence = {f"E{i}": {"location": row["location"], "text": row["text"]}
                for i, row in enumerate(record["evidence"], 1) if row["location"] in citations}
    with st.expander("Cited passages and required facts"):
        for ident, row in evidence.items():
            st.text(f"{ident} · {row['location'].replace('::', ' · ')}\n{row['text']}")
        for i, fact in enumerate(facts, 1):
            st.text(f"F{i} · {fact}")
    lines = st.text_area("Check the claim list · one factual claim per line",
                         value="\n".join(draft_claims(record["answer"])), key="claims_" + key)
    claims = [line.strip() for line in lines.splitlines() if line.strip()]
    key = digest(key + lines)
    suggested = None
    judge = settings()[3]
    if judge and claims and evidence and judge_applicable(record["profile"], record["question"], record["status"]):
        suggestion_key = "suggested_" + digest(key + judge)
        suggested = state.get(suggestion_key)
        approved = True
        if judge in ONLINE:
            approved = st.checkbox("I approve sending this checklist, claims, answer, question and cited text to Anthropic.",
                                   key="consent_" + key)
        if st.button(f"Suggest matches with {model_name(judge)}", disabled=not approved) and approved:
            with st.spinner("Checking claims against cited passages and the independent checklist…"):
                matches = LLMAsJudge(judge).assess_claims(record["question"], record["answer"], claims, evidence, facts)
            suggested = state[suggestion_key] = (model_name(judge), matches)
        if suggested:
            st.subheader(f"Judge suggestions · {suggested[0]}")
            st.caption("Provisional claim matches. Retrieval still uses your location labels.")
            show_metrics(scores(found, ref, claims, suggested[1], relevant))
    st.subheader("Human review")
    st.caption("Confirm the evidence for each claim. A fact counts once, even if several supported claims cover it.")
    reviews = []
    seed = {m["claim"]: m for m in suggested[1]} if suggested else {}
    for i, claim in enumerate(claims, 1):
        st.text(f"C{i} · {claim}")
        default = seed.get(i, {})
        suffix = f"{key}_{i}_{digest(repr(suggested))}"
        ids = st.multiselect(f"Supporting citations for C{i}", list(evidence), default=default.get("evidence", []),
                             format_func=lambda k: k + " · " + evidence[k]["location"].replace("::", " · "),
                             key="ids_" + suffix)
        covered = []
        if ids and facts:
            covered = st.multiselect(f"Facts covered by C{i}", list(range(1, len(facts)+1)),
                                     default=default.get("facts", []), key="covered_" + suffix,
                                     format_func=lambda n: f"F{n} · {facts[n-1]}")
        reviews.append({"claim": i, "evidence": ids, "facts": covered})
    # A change to a claim match needs a fresh confirmation.
    confirmed = st.checkbox("I checked all claims and left unsupported claims without citations.",
                            key="confirmed_" + digest(key + repr((reviews, relevant))), disabled=not claims)
    values = scores(found, ref, claims, reviews if confirmed else None, relevant)
    show_metrics(values)
    if st.button("Save human review", type="primary", disabled=not confirmed):
        save_review(record, ref, values, "human", reviews)
        st.success("Saved scores and missing items locally.")


def question_file():
    """Score a whole set of questions with known answers against one built dataset."""
    from rag_core.datasets import saved_datasets
    from rag_core.suite import markdown_report, summary
    from rag_core.suite_run import run_saved
    st.caption("Run many questions with known answers against a dataset you built on Sources, and see which ones the app "
               "gets right. Retrieval-only is fast and uses no answer model; with answers it also checks the facts in each answer.")
    datasets = list(saved_datasets())
    if not datasets:
        st.info("Build a dataset on the Sources page first.")
        return
    name = st.selectbox("Dataset", datasets, key="qf_dataset")
    path = st.text_input("Questions file", key="qf_path", placeholder="data/questions/chunking_demo.json",
                         help="JSON with a `queries` list. Each query has `expected_output` with `facts` and/or `sources`.")
    answers = st.toggle("Also generate and check answers (slow)", key="qf_answers")
    if st.button("Run questions", type="primary", disabled=not path.strip(), icon=":material/play_arrow:"):
        bar = st.progress(0.0, text="Starting…")
        try:
            results = run_saved(name, path.strip(), answers=answers,
                                progress=lambda done, total: bar.progress(done / total, text=f"Question {done} of {total}"))
        except (OSError, ValueError, KeyError) as error:
            bar.empty()
            st.error(f"Could not run that file. {error}")
            return
        bar.empty()
        state.qf_result = (name, path.strip(), results)
    if found := state.get("qf_result"):
        name, path, results = found
        st.write(f"**{name}** · `{Path(path).name}` · {len(results)} questions")
        st.json(summary(results), expanded=True)
        st.dataframe([{k: r[k] for k in ("id", "query", "source_found", "answer_ok") if k in r} for r in results],
                     hide_index=True, width="stretch", alt="Result for each question")
        st.download_button("Download report", markdown_report(f"{name} · {Path(path).name}", results),
                           file_name="evaluation_report.md", on_click="ignore")


load_local_env()
st.set_page_config(page_title="Evaluation", page_icon="📋", layout="wide")
require_local_session()
workspace("Evaluation")
st.title("Evaluation")
state = st.session_state
modes = ["Latest answer", "Reference questions", "Question file"]
if enabled("RAG_KEEP_EVIDENCE"):
    modes.append("History")
mode = st.radio("Review", modes, horizontal=True)
try:
    if mode == "Reference questions":
        checklist()
    elif mode == "Question file":
        question_file()
    elif mode == "History":
        if RUN_LOG.exists() and SCORE_XLSX.exists() and st.button("Refresh judge scores"):
            rebuild_score_workbook()
            st.success("Judge Scores is current.")
        for path, title in [(RUN_LOG, "Download JSON run history"), (SCORE_XLSX, "Download project tracker")]:
            if path.exists():
                st.download_button(title, path.read_bytes(), file_name=path.name, on_click="ignore")
    elif "result" in state:
        review_answer(state.result[1])
    else:
        st.info("Generate an answer first, or choose Reference questions to build a checklist.")
except (OSError, ValueError, RuntimeError, ImportError) as error:
    st.error(f"Could not finish this evaluation. {error}")

