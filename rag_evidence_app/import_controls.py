"""Use one database for every included data file, with a single batch action."""

from pathlib import Path

import streamlit as st

from rag_core.connectors.capabilities import CSV, DATA, file_size
from rag_core.tables.bulk import current, load_batch, table_bindings
from rag_core.tables.storage import ENGINES, checksum, destination, lookup_import, recalled


def attach_imports(sources):
    """Restore the pinned dataset version before offering a new batch."""
    direct = st.session_state.setdefault("direct_paths", set())
    for source in sources:
        if source["connector"] in DATA | {"excel"} and source["path"] not in direct:
            pinned = st.session_state.get("dataset_imports", {}).get(source["path"])
            saved = lookup_import(source["path"], pinned) if pinned else recalled(source["path"])
            if saved:
                source["binding"] = saved
                source["stale"] = saved["digest"] != checksum(Path(source["path"]))


def data_settings(sources):
    """Apply dataset-wide handling before constructing document pipelines and the grid."""
    state = st.session_state
    candidates = [s for s in sources if s["connector"] in DATA | {"excel"}]
    if not candidates:
        return None
    small = [s for s in candidates if s["connector"] == "excel"]
    csvs = [s for s in candidates if s["connector"] in CSV]
    st.subheader("Data destination")
    keep, as_data = False, False
    if csvs:
        keep = st.checkbox("Keep CSV files in place", key="bulk_direct_csv",
                           value=all(s["path"] in state.direct_paths for s in csvs),
                           help="Read all included CSVs directly with DuckDB. No tables are created for these files.")
    if small:
        as_data = st.checkbox("Load small Excel workbooks as data", key="bulk_small_excel",
                              value=any(s.get("binding") for s in small),
                              help="By default, small Excel workbooks use document search.")
    batch = []
    for source in candidates:
        if (source["connector"] in CSV and keep) or (source["connector"] == "excel" and not as_data):
            source.pop("binding", None)
            source.pop("stale", None)
            continue
        if source["connector"] == "excel":
            source["connector"] = "excel_data"
        if source["path"] not in state.skipped_paths:
            batch.append(source)
    if not batch:
        return None
    previous = next((s["binding"] for s in batch if s.get("binding")), {})
    engine = st.radio("Destination database", list(ENGINES), format_func=ENGINES.get, horizontal=True,
                      index=list(ENGINES).index(previous.get("engine", "duckdb")), key="bulk_engine")
    try:
        target = destination(engine)
        if engine == "mysql":
            st.text(f"MySQL · {target}")
            st.caption("Uses the configured connection and import account in work/.env.")
        else:
            if previous.get("engine") == engine:
                target = previous["target"]
            target = st.text_input("Database path", target, key="bulk_path_" + engine).strip()
            if not target:
                raise ValueError("Enter a database path for the batch.")
            target = str(Path(target).expanduser().resolve())
    except (ValueError, OSError, RuntimeError) as exc:
        st.warning(str(exc))
        target = ""
    st.caption("One database for all included data files. Table names come from filenames and worksheet names. "
               "Each populated Excel tab gets a table. Duplicate names receive a number. Existing tables stay intact.")
    for source in batch:
        source["bulk_data"] = True
        source["bulk_pending"] = not target or not current(
            source.get("binding"), engine, target, checksum(Path(source["path"])))
    return engine, target


def _run_batch(files, engine, target):
    """Publish each success straight away so a retry can skip finished files."""
    state = st.session_state
    progress = st.progress(0.0, text="Checking the destination…")
    report = []

    def advance(index, name, sheet, rows):
        label = f"{index+1} of {len(files)} · {name}"
        if sheet:
            label += f" · {sheet}"
        if rows:
            label += f" · {rows:,} rows"
        progress.progress(index / len(files), text=label)

    try:
        for item in load_batch(files, engine, target, advance):
            source = item.source
            if item.binding:
                state.direct_paths.discard(source["path"])
                state.dataset_imports[source["path"]] = item.binding["import_id"]
                for entry in table_bindings(item.binding):
                    report.append({"File": source["label"], "Worksheet": entry["sheet"], "Status": item.status,
                                   "Table": entry["table"], "Rows": entry["rows"], "Details": ""})
            else:
                report.append({"File": source["label"], "Status": item.status, "Details": item.error})
    except Exception as exc:
        detail = str(exc) if isinstance(exc, ValueError) else "Check the path, database connection and permissions."
        progress.empty()
        st.error(f"Could not open {ENGINES[engine]}. {detail}")
        return
    progress.progress(1.0, text="Batch finished")
    state.bulk_report = (engine, target, report)
    state.pop("collection_key", None)
    state.pop("result", None)
    st.rerun()


def import_controls(included, settings):
    """Only files from the checked grid can reach the writer."""
    if not settings:
        return True
    engine, target = settings
    files = [s for s in included if s.get("bulk_data")]
    pending = [s for s in files if s.get("bulk_pending")]
    if not files:
        return True
    ready = len(files) - len(pending)
    st.subheader("Bulk load")
    st.caption(f"{ENGINES[engine]} · {len(files):,} files · {ready:,} ready · {len(pending):,} pending · "
               f"{file_size(sum(s['size_bytes'] for s in pending))} to check")
    report = st.session_state.get("bulk_report")
    if report and report[:2] == (engine, target):
        failures = [r for r in report[2] if r["Status"] == "Failed"]
        if failures:
            st.warning(f"{len(failures)} files failed in the last batch. Clean up unreadable files and re-upload "
                       "them, then retry. Successful tables are kept.")
            st.dataframe([{"File": r["File"], "Details": r["Details"]} for r in failures],
                         hide_index=True, width="stretch")
        else:
            st.success(f"Last batch finished · {len(report[2]):,} tables loaded or reused.")
    if pending:
        if st.button("Load data files", type="primary", disabled=not target,
                     help="Process the pending files together. Successful files are skipped when you retry."):
            _run_batch(pending, engine, target)
        st.caption("Load the pending files or uncheck Include before saving the dataset.")
    if ready:
        with st.expander("Table mapping"):
            rows = [{"File": s["label"], "Worksheet": b["sheet"], "Table": b["table"], "Rows": b["rows"]}
                    for s in files if not s["bulk_pending"] for b in table_bindings(s["binding"])]
            st.dataframe(rows, hide_index=True, width="stretch")
    return not pending
