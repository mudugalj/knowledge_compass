"""Build a bounded CSV request from real headers. Users never need to write SQL."""

from pathlib import Path

import streamlit as st

from rag_core.connectors.csv_large import CSVQuery, OPERATIONS, headers
from rag_core.tables.xsd import is_schema


def csv_controls(tables, dataset=""):
    if not tables:
        return None
    files = {s["label"]: s for s in tables}
    with st.expander("Table lookups and calculations"):
        mode = st.radio("Table selection", ["Automatic", "Choose a file", "Off"], horizontal=True,
                        key=f"table_mode_{dataset}")
        if mode == "Off":
            return {}
        if mode == "Automatic":
            if any(map(is_schema, tables)):
                st.caption('For XSD, try “Which reporting dimensions use Loans and Advances?” '
                           'The lookup follows matching labels and keys to fields in this schema.')
            st.caption("Automatic matching uses filenames, descriptions, column names and linked documents. Try "
                       "report=A1 cell=C4. Choose a file to resolve a tie or set filters yourself.")
            return None

        label = st.selectbox("Data source", list(files))
        source = files[label]
        if binding := source.get("binding"):
            names = binding["headers"]
            st.caption(f"{binding['engine']} · {binding['table']} · {binding['rows']:,} rows")
        else:
            names = headers(Path(source["path"]))
        operation = st.selectbox("Calculation", list(OPERATIONS), format_func=OPERATIONS.get)
        column, columns = "", ()
        if operation == "rows":
            columns = tuple(st.multiselect("Return columns", names, placeholder="All columns"))
        elif operation != "count":
            column = st.selectbox("Numeric column", names)
        keys = st.multiselect("Match these columns exactly", names)
        equals = {name: st.text_input(f"{name} equals", key=f"csv_{dataset}_{label}_{name}") for name in keys}
        if is_schema(source) and operation == "rows" and not columns and not keys:
            st.caption("Ask about an XSD label to trace its uses. Select columns or filters for a raw row lookup.")
        elif not keys:
            st.caption("All rows are eligible. Row views return the first matching records. Calculations use all matches.")
        else:
            st.caption("Values are case sensitive. All selected conditions must match.")
        return {label: CSVQuery(operation, column, equals, columns)}
