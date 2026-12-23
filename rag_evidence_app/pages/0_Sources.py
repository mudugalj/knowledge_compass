"""Sources: scan a folder, see where each file will go, then load data and embed documents.

Two ways in. "Build all" does everything with the defaults. "Scan" lists every file with a checkbox so you can
load the data files into the database, embed the documents, and compare chunking strategies file by file first.
"""

import sys
import time
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_core.chunk_compare import DEFAULT, NOTES, STRATEGIES, best, compare, explain  # noqa: E402
from rag_core.dataset_removal import delete_dataset, plan_removal  # noqa: E402
from rag_core.datasets import saved_datasets  # noqa: E402
from rag_core.ingest import (PLANS, can_chunk, embed, embed_cost, ingest, load, proposed_metadata, recommended_plan,  # noqa: E402
                             scan, set_chunking, set_metadata, set_plan, table_files, table_plan, table_rows)
from rag_core.metadata import DOC_TYPES  # noqa: E402
from rag_core.suite import load_queries  # noqa: E402
from rag_evidence_app.workspace import workspace  # noqa: E402

ICONS = {"ready": ":material/check_circle:", "text only": ":material/article:", "skipped": ":material/remove_circle_outline:"}
LIVE_COLUMNS = {"label": "File", "format": "Format", "goes_to": "Goes to",
                "progress": st.column_config.ProgressColumn("Progress", min_value=0.0, max_value=1.0, format="percent"),
                "passages": st.column_config.TextColumn("Passages", width="small"),
                "status": st.column_config.TextColumn("Status", width="small"), "technique": "How it is prepared"}
MEANING = ("Chunks · searched by meaning",)


def passages(row) -> str:
    return "—" if row.passages is None else f"{row.passages:,}"


def live_table(rows, target) -> None:
    """One row per file with a progress bar; redrawn while a step runs."""
    shown = [asdict(row) | {"passages": passages(row)} for row in rows]
    target.dataframe(shown, column_config=LIVE_COLUMNS, hide_index=True, width="stretch", column_order=list(LIVE_COLUMNS),
                     alt="Progress of each file while it is loaded or embedded")


def run_step(step, folder_scan, labels=None) -> None:
    """Run load or embed with a progress bar and a live table, then rerun to show the new statuses."""
    bar = st.progress(0.0, text="Starting…")
    table, last = st.empty(), [0.0]

    def changed(_row):  # redraw at most four times a second: embedding reports every chunk
        if time.monotonic() - last[0] > 0.25:
            last[0] = time.monotonic()
            live_table(folder_scan.rows, table)

    try:
        step(folder_scan, labels, progress=lambda message, fraction: bar.progress(min(fraction, 1.0), text=message),
             on_file=changed)
    except (OSError, ValueError) as error:
        st.session_state.sources_message = ("error", str(error))
    else:
        st.session_state.ask_dataset = folder_scan.name
        st.session_state.sources_message = ("done", f"{step.__name__.capitalize()} finished.")
    st.rerun()


def build_all(folder: str) -> None:
    """Scan, load and embed everything with the defaults, then keep the scan so the files can be reviewed."""
    bar = st.progress(0.0, text="Starting…")
    table, planned, last = st.empty(), {}, [0.0]

    def on_plan(rows):
        planned["rows"] = rows
        live_table(rows, table)

    def changed(_row):
        if time.monotonic() - last[0] > 0.25:
            last[0] = time.monotonic()
            live_table(planned["rows"], table)

    try:
        result = ingest(folder, progress=lambda message, fraction: bar.progress(min(fraction, 1.0), text=message),
                        on_plan=on_plan, on_file=changed)
    except (OSError, ValueError) as error:
        st.session_state.sources_message = ("error", str(error))
    else:
        st.session_state.sources_report = result
        st.session_state.ask_dataset = result.dataset
        st.session_state.pop("scan", None)
        st.session_state.sources_message = ("built", "")
    st.rerun()


def open_scan(folder: str) -> None:
    try:
        st.session_state.scan = scan(folder)
    except (OSError, ValueError) as error:
        st.session_state.sources_message = ("error", str(error))
        st.session_state.pop("scan", None)
    else:
        st.session_state.sources_message = None
        st.session_state.pop("compare", None)
        st.session_state.pop("sources_report", None)
        st.session_state.editor_version = st.session_state.get("editor_version", 0) + 1


def core(strategy: str) -> str:
    return strategy.partition("+")[0]


def table_frame(folder_scan) -> pd.DataFrame:
    ticked = st.session_state.get("select_all", False)
    return pd.DataFrame([{"Select": ticked, "File": r.label, "Format": r.format, "Goes to": r.goes_to,
                          "Chunking": core(r.chunking) if r.chunking else None, "Status": r.status,
                          "Passages": passages(r), "How it is prepared": r.technique} for r in folder_scan.rows])


def apply_choices(folder_scan, edited: pd.DataFrame) -> list[str]:
    """Copy the strategies chosen in the table onto the scan. Returns the labels that were ticked."""
    for _, line in edited.iterrows():
        unit = folder_scan.units[line["File"]]
        if unit.kind == "chunk" and line["Chunking"] and line["Chunking"] != core(unit.row.chunking):
            set_chunking(folder_scan, line["File"], f"{line['Chunking']}+metadata")
    return edited.loc[edited["Select"], "File"].tolist()


def tables_panel(folder_scan) -> None:
    """One choice per data file: load it into the database, chunk it as text, or both. The sizing rule is only the default."""
    files = table_files(folder_scan)
    if not files:
        return
    st.markdown("**Tables: database, chunks or both?**")
    st.caption("Database answers counts, filters and joins exactly. Chunks are searched by meaning, which suits typed text "
               "or a table converted from JSON. The default follows the size of the file; change it when you know better.")
    labels = {key: text for key, text in PLANS.items()}
    frame = pd.DataFrame([{"File": name, "Rows": table_rows(folder_scan, name),
                           "Use": labels[table_plan(folder_scan, name)],
                           "Suggested": labels[recommended_plan(folder_scan, name)],
                           "Note": embed_cost(folder_scan, name) if table_plan(folder_scan, name) != "database" else
                                   ("" if can_chunk(folder_scan, name) else "Database only for this format")}
                          for name in files])
    edited = st.data_editor(
        frame, hide_index=True, width="stretch", key=f"plan_{st.session_state.editor_version}",
        disabled=["File", "Rows", "Suggested", "Note"],
        column_config={"Use": st.column_config.SelectboxColumn("Use", options=list(labels.values()), width="medium"),
                       "Rows": st.column_config.NumberColumn("Rows", format="%d", width="small")},
        alt="For each data file, choose whether it goes to the database, to chunks, or both")
    changed = False
    by_text = {text: key for key, text in labels.items()}
    for _, line in edited.iterrows():
        wanted = by_text[line["Use"]]
        if wanted != table_plan(folder_scan, line["File"]):
            try:
                set_plan(folder_scan, line["File"], wanted)
                changed = True
            except ValueError as error:
                st.error(str(error))
    if changed:
        st.session_state.editor_version += 1
        st.rerun()
    slow = [name for name in files if table_plan(folder_scan, name) != "database" and embed_cost(folder_scan, name)]
    if slow:
        st.warning(f"Long embedding run for {', '.join(slow)}. Choose Database only to skip it, or go ahead if the text matters.",
                   icon=":material/schedule:")


def metadata_panel(folder_scan, chosen: list[str]) -> None:
    """Show the tags that filtering will use for each ticked document. Accept them as they are, or correct them."""
    labels = [label for label in chosen if folder_scan.units[label].kind == "chunk"]
    with st.expander("Review metadata tags used for filtering"):
        st.caption("Every passage carries these tags. A question that names a period (2025Q2) or a kind of document (policy) "
                   "scores higher on passages whose tags agree, and the tags are shown in citations. "
                   "The app proposes them from the file name, title and first pages. Leave a row alone to accept it, "
                   "or change a cell and save.")
        if not labels:
            st.caption("Tick documents above to see their proposed tags.")
            return
        rows = []
        for label in labels:
            found = proposed_metadata(folder_scan, label)
            kept = folder_scan.units[label].member.get("metadata") or {}
            use = {**found, **kept}
            rows.append({"File": label, "Title": use["title"], "Type": use["doc_type"],
                         "Period": ", ".join(use.get("period") or []),
                         "Corrected": "yes" if kept else "no", "Sections read": found["sections"],
                         "Headings found": " | ".join(found["headings"][:4])})
        edited = st.data_editor(
            pd.DataFrame(rows), hide_index=True, width="stretch", key=f"meta_{st.session_state.editor_version}_{len(labels)}",
            disabled=["File", "Corrected", "Sections read", "Headings found"],
            column_config={"Type": st.column_config.SelectboxColumn("Type", options=sorted({*DOC_TYPES, "document"}), width="small"),
                           "Period": st.column_config.TextColumn("Period", help="Comma separated, for example 2025Q2, 2025"),
                           "Title": st.column_config.TextColumn("Title", width="large")},
            alt="Proposed metadata tags per document: title, type and period; editable")
        st.caption("Also tagged on every passage, automatically: source type, page or slide, the nearest heading, and a "
                   "section type (definition, process, table or figure, general).")
        if st.button("Save tag changes", icon=":material/check:"):
            for _, line in edited.iterrows():
                set_metadata(folder_scan, line["File"], {"title": line["Title"], "doc_type": line["Type"], "period": line["Period"]})
            st.rerun()


def compare_panel(folder_scan, chosen: list[str]) -> None:
    """Compare strategies on the ticked documents, using questions whose answers are known."""
    units = [folder_scan.units[label] for label in chosen if folder_scan.units[label].kind == "chunk"]
    with st.expander("Compare chunking strategies before you embed"):
        st.caption("Chunks are the pieces a document is cut into. Each strategy cuts differently. Tick files above, "
                   f"pick questions with known answers, and compare. If no strategy is clearly better, `{DEFAULT}` stays.")
        picked = st.multiselect("Strategies to compare", STRATEGIES, default=list(STRATEGIES), key="compare_strategies")
        path = st.text_input("Questions file", key="compare_questions", placeholder="data/questions/chunking_mas610.json",
                             help="A JSON question file where each question lists `facts`: text that the right passage contains.")
        ready = bool(units and picked and path.strip())
        if st.button("Compare on ticked documents", disabled=not ready, icon=":material/compare_arrows:"):
            try:
                cases = load_queries(path.strip())
            except (OSError, ValueError, KeyError) as error:
                st.error(f"Could not read the questions file: {error}")
                return
            bar = st.progress(0.0, text="Starting…")
            try:
                results = compare([u.member for u in units], cases, picked,
                                  progress=lambda message, fraction: bar.progress(min(fraction, 1.0), text=message))
            except (OSError, ValueError) as error:
                bar.empty()
                st.error(str(error))
                return
            bar.empty()
            st.session_state.compare = {"files": [u.row.label for u in units], "results": results, "best": best(results),
                                        "questions_file": Path(path.strip()).name,
                                        "cases": [{"Question": c["query"], "Text the right passage contains": " · ".join(c["facts"])}
                                                  for c in cases if c["facts"]]}
        if not units:
            st.caption("Tick at least one document that is searched by meaning (a PDF, Markdown or slides).")
        show_comparison(folder_scan)


def show_comparison(folder_scan) -> None:
    found = st.session_state.get("compare")
    if not found:
        return
    results, winner = found["results"], found["best"]
    st.markdown(f"**Recommended: `{winner}`**")
    st.write(explain(results, winner))
    frame = pd.DataFrame([{
        "Strategy": r["strategy"], "What it does": NOTES[r["strategy"]], "Chunks": r["chunks"], "Avg size": r["avg_chars"],
        "Recall@1": r["recall@1"], "Recall@3": r["recall@3"], "Recall@5": r["recall@5"],
        "Precision@3": r["precision@3"], "Precision@5": r["precision@5"], "Rank score": r["mrr"],
        "Seconds": r["index_seconds"]} for r in results])
    scores = ("Recall@1", "Recall@3", "Recall@5", "Precision@3", "Precision@5", "Rank score")
    st.dataframe(frame, hide_index=True, width="stretch", alt="Recall, precision and cost of each chunking strategy",
                 column_config={**{name: st.column_config.NumberColumn(name, format="%.2f") for name in scores},
                                "Strategy": st.column_config.TextColumn("Strategy", width="small"),
                                "What it does": st.column_config.TextColumn("What it does", width="medium")})
    st.caption("**Recall@k**: share of questions whose answer is in the top k passages. **Precision@k**: share of the top k "
               "passages that contain the answer. **Rank score**: 1 means the right passage is always first. "
               "**Seconds** includes any cached work, so compare it loosely.")
    questions = len(found["cases"])
    st.caption(f"Evaluation set: `{found['questions_file']}` · {questions} questions with known answers. "
               "Questions come from a file for now; they will come from the Evaluation page.")
    with st.expander(f"See the {questions} questions"):
        st.dataframe(pd.DataFrame(found["cases"]), hide_index=True, width="stretch", alt="The questions used to compare strategies")
    label = f"Use {winner} for the compared files" if winner != DEFAULT else f"Keep {DEFAULT} for the compared files"
    if st.button(label, icon=":material/check:"):
        for name in found["files"]:
            if name in folder_scan.units and folder_scan.units[name].kind == "chunk":
                set_chunking(folder_scan, name, f"{winner}+metadata")
        st.session_state.editor_version += 1
        st.rerun()


def scan_view(folder_scan) -> None:
    st.subheader(f"{folder_scan.name} · {len(folder_scan.units)} items")
    st.caption("Tick files, then **Load** the data files into the database or **Embed** the documents. "
               "Pick a chunking strategy per document first if you like; the default is `fixed`.")
    tables_panel(folder_scan)
    edited = st.data_editor(
        table_frame(folder_scan), hide_index=True, width="stretch", key=f"files_{st.session_state.editor_version}",
        disabled=["File", "Format", "Goes to", "Status", "Passages", "How it is prepared"],
        column_config={"Select": st.column_config.CheckboxColumn("Select", width="small"),
                       "Chunking": st.column_config.SelectboxColumn(
                           "Chunking", options=[core(s) for s in STRATEGIES], width="small",
                           help="Only for documents searched by meaning. Data files are not chunked."),
                       "Passages": st.column_config.TextColumn("Passages", width="small"),
                       "Status": st.column_config.TextColumn("Status", width="small")},
        alt="Files in the folder: tick to select, choose a chunking strategy for documents")
    chosen = apply_choices(folder_scan, edited)
    data = [label for label in chosen if folder_scan.units[label].kind in {"db", "table"}]
    docs = [label for label in chosen if folder_scan.units[label].kind == "chunk"]
    everything = [label for label, u in folder_scan.units.items() if u.kind in {"db", "table"}]
    first, second, third, _ = st.columns([1, 1, 1, 2])
    do_load = first.button(f"Load {len(data)} into database", disabled=not data, icon=":material/database:", width="stretch")
    do_embed = second.button(f"Embed {len(docs)} documents", disabled=not docs, icon=":material/neurology:", width="stretch")
    all_ticked = st.session_state.get("select_all", False)
    if third.button("Clear selection" if all_ticked else "Select all", icon=":material/select_all:", width="stretch"):
        st.session_state.select_all = not all_ticked
        st.session_state.editor_version += 1  # a new table key drops the ticks made by hand
        st.rerun()
    metadata_panel(folder_scan, chosen)
    compare_panel(folder_scan, chosen)
    if do_load:
        run_step(load, folder_scan, set(data))
    if do_embed:
        run_step(embed, folder_scan, set(docs))
    if everything and not data and not docs:
        st.caption("Data files (tables, CSV, Parquet) are loaded into the database. Documents are chunked and embedded.")


def message() -> None:
    kind, text = st.session_state.get("sources_message") or (None, "")
    if kind == "error":
        st.info(f"{text} Check the folder path and try again.")
    elif kind == "done":
        st.success(text)
        st.page_link("app.py", label="Ask a question", icon=":material/search:")


def suggestions(built) -> list[str]:
    """Example questions that fit what was just built, so the first question is easy to write."""
    labels = " ".join(f"{f.label} {f.detail}" for f in built.files).lower()
    ideas = ["Summarise the main points of these documents."]
    if "pipeline" in labels:
        ideas = ["What is the logic for column <name> across all modules?", "Which jobs write the table <name>?",
                 "What does the <job name> job do?"]
    elif "text-to-sql" in labels:
        ideas = ["How many rows are there for <value>?", "What is the total <column> by <column>?"] + ideas
    elif any(word in labels for word in (".xlsx", ".csv")):
        ideas = ["What value is shown for <field>?"] + ideas
    return ideas


def show_report() -> None:
    built = st.session_state.get("sources_report")
    if not built:
        return
    st.success(f"**{built.dataset}** is ready: {len(built.files)} files, {built.chunks:,} searchable passages.")
    st.page_link("app.py", label="Ask a question", icon=":material/search:")
    st.caption("Try: " + "  ·  ".join(f"“{idea}”" for idea in suggestions(built)))
    with st.expander("Problems and notes per file", expanded=bool(built.problems)):
        for item in built.files:
            st.markdown(f"{ICONS.get(item.status, '')} **{item.label}** · {item.status}"
                        + (f" · {item.detail}" if item.detail else ""))


def dataset_list() -> None:
    datasets = saved_datasets()
    if not datasets:
        return
    st.subheader("Your datasets")
    for name, dataset in datasets.items():
        left, right = st.columns([5, 1], vertical_alignment="center")
        count = len(dataset.members)
        left.markdown(f"**{name}** · {count} file{'' if count == 1 else 's'}")
        with right.popover("Delete", icon=":material/delete:"):
            st.write("Removes this dataset and its saved passages. Your files stay where they are.")
            if st.button("Delete", key=f"delete_{name}", type="primary"):
                delete_dataset(plan_removal(name))
                st.session_state.pop("sources_report", None)
                st.session_state.pop("scan", None)
                st.rerun()


workspace("Sources")
st.session_state.setdefault("editor_version", 0)
st.title("Sources")
st.caption("Point to a folder of PDFs, slides, Markdown, Excel, CSV or Parquet. Build everything in one click, "
           "or scan first and choose, file by file, how each one is prepared.")
folder = st.text_input("Folder path", placeholder="/Users/you/knowledge_base/my_folder")
build_clicked, scan_clicked, _ = st.columns([1, 1, 4])
if build_clicked.button("Build all", type="primary", disabled=not folder.strip(), width="stretch"):
    build_all(folder.strip())
if scan_clicked.button("Scan and choose", disabled=not folder.strip(), width="stretch", icon=":material/fact_check:"):
    open_scan(folder.strip())
message()
if "scan" in st.session_state:
    scan_view(st.session_state.scan)
show_report()
dataset_list()
