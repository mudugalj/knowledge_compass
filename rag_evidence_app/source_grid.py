"""One checkbox per file, regardless of how many chunk methods are selected."""

import hashlib
import streamlit as st

from rag_core.index_cache import Status
from rag_core.connectors.capabilities import CSV, NATIVE, file_size, needs_import


def handling(source):
    connector = source["connector"]
    if source.get("bulk_pending"):
        return "Changed · Reload" if source.get("stale") else "Data · Pending bulk load"
    if connector in CSV:
        return "Data · Keep as CSV"
    if needs_import(source):
        return "Data · Load into a table"
    if connector in NATIVE:
        return "Code · AST lineage" if connector.endswith("_code") else "Database · Schema"
    return "Document · Chunk and embed"


def choose_files(sources, collections):
    state = st.session_state
    skipped = state.setdefault("skipped_paths", set())
    notes = state.setdefault("source_descriptions", {})
    rows = {s["path"]: {"Include": s["path"] not in skipped, "Source": s["label"],
                         "Size": file_size(s["size_bytes"] if s["connector"] != "mysql" else None),
                         "Handling": handling(s),
                         "Description": notes.get(s["path"], s.get("binding", {}).get("description", ""))}
            for s in sources}
    for source in sources:
        if not source.get("bulk_pending") and (binding := source.get("binding")):
            prefix = "File changed · " if source.get("stale") else ""
            label = f"{1+len(binding['other_sheets'])} tables" if binding.get("other_sheets") else binding["table"]
            rows[source["path"]]["Handling"] = prefix + f"{binding['engine']} · {label}"
    jobs = []
    for method, collection in collections.items():
        for source, pipeline in collection.pipelines:
            if source["path"] in skipped:
                rows[source["path"]][method] = "Skipped"
                continue
            status = pipeline.inspect_index(summary_only=True)
            stats = pipeline.index_stats
            label = status.value
            if status == Status.READY:
                label = f"Ready · {stats['chunk_count']:,} chunks"
                if stats.get("metadata_cleared"):
                    label += " · tags cleared"
            rows[source["path"]][method] = label
            jobs.append((source, method, pipeline, status))

    if jobs:
        for row in rows.values():
            for method in collections:
                row.setdefault(method, "—")
    st.caption("Uncheck Include to skip a file for indexing, loading and questions. Its saved index stays on disk.")
    st.caption("Edit Description for any file. Add business terms, abbreviations or reporting scope. "
               "Save the dataset to reuse your descriptions. Table matching also reads the column names.")
    left, right, _ = st.columns([1, 1, 3])
    if left.button("Include all"):
        skipped.difference_update(rows)
        state.grid_revision = state.get("grid_revision", 0) + 1
    if right.button("Skip all"):
        skipped.update(rows)
        state.grid_revision = state.get("grid_revision", 0) + 1

    # Keep the editor's original rows stable across cell edits. Streamlit replays its edits.
    identity = repr([(path, [(k, v) for k, v in row.items() if k not in {"Include", "Description"}]) for path, row in rows.items()])
    key = f"grid_{state.get('grid_revision', 0)}_" + hashlib.sha256(identity.encode()).hexdigest()[:12]
    if key not in state or state.get("grid_id") != key or "grid_seed" not in state:
        state.grid_seed = [dict(row, Include=path not in skipped) for path, row in rows.items()]
        state.grid_id = key
    edited = st.data_editor(state.grid_seed, hide_index=True, key=key, width="stretch",
                            disabled=[c for c in state.grid_seed[0] if c not in {"Include", "Description"}],
                            column_config={"Include": st.column_config.CheckboxColumn(required=True),
                                           "Description": st.column_config.TextColumn("Description", width="large",
                                               help="Optional search terms, e.g. customer deposits, liquidity, retail balances")})
    previous = set(skipped)
    for path, row in zip(rows, edited):
        notes[path] = (row.get("Description") or "").strip()
        if row["Include"]:
            skipped.discard(path)
        else:
            skipped.add(path)
    if previous != skipped:
        st.rerun()
    selected = [s for s in sources if s["path"] not in skipped]
    for source in selected:
        source["description"] = notes[source["path"]]
    ready, pending = [], []
    for source, method, pipeline, status in jobs:
        if source["path"] not in skipped:
            target = ready if status == Status.READY else pending
            target.append((source["label"], method, pipeline))
    return selected, ready, pending
