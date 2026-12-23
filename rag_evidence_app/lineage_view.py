"""Show a cell trace: how the cell was found, the flow from report to staging mart, and each level's SQL."""

from html import escape

import streamlit as st

ARROW = '<div style="text-align:center;line-height:1;opacity:.5">↓</div>'
BOX = ('<div style="border:1px solid var(--kb-line);border-left:4px solid {colour};border-radius:8px;'
       'padding:6px 10px;background:var(--kb-card);color:var(--kb-ink)"><b>{title}</b>'
       '<div style="font-size:12px;opacity:.75">{detail}</div></div>')
SHOWN = ("report", "currency", "product_family", "country", "col_code", "row_code", "row_label",
         "counterparty_filter", "residence_filter")


def box(title, detail, colour):
    return BOX.format(title=escape(title), detail=escape(detail), colour=colour)


def count(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def flow(result) -> str:
    cell = result["cell"]
    parts = [box(cell["cell_id"], cell.get("row_label") or "Report cell", "#e5484d")]
    last = []
    for item in result["levels"]:
        a = item["analysis"]
        detail = ("Could not be parsed; see the SQL below." if not a["ok"] else
                  f"reads {', '.join(a['reads']) or 'no table'} · {count(len(a['joins']), 'join')} · "
                  f"{count(len(a['filters']), 'filter')}" + (" · grouped" if a["group_by"] else ""))
        parts.append(box(item["level"], detail, "#2f6feb"))
        last = a.get("reads", last) or last
    if last:
        parts.append(box("Source tables at the lowest level", ", ".join(last), "#12a594"))
    return ARROW.join(parts)


def show_trace(result, invoked_by=""):
    with st.expander(f"Agent steps · {len(result['steps'])}"):
        if invoked_by:
            st.text(invoked_by)
        for number, step in enumerate(result["steps"], 1):
            st.text(f"{number}. {step}")
    if result["kind"] == "none":
        st.info(f"No matching cell among {result['total']}. Give the full cell name, or product, currency and column.")
        return
    if result["kind"] == "choose":
        st.info(f"{result['total']} cells match. Ask again with one cell name, or add currency, column or country.")
        st.dataframe([{"cell_id": c["cell_id"], **{k: c.get(k) for k in SHOWN if c.get(k)}} for c in result["cells"]],
                     hide_index=True, width="stretch")
        return
    cell = result["cell"]
    with st.container(border=True, key="trace_panel"):
        st.subheader("Cell trace")
        st.text(cell["cell_id"])
        if result.get("explanation"):
            st.markdown(result["explanation"])
            st.caption(f"Written by {result['model']} from the parsed SQL. Check it against the levels below.")
        elif result.get("explain_error"):
            st.warning(f"No written explanation: {result['explain_error']}")
        st.markdown("**Lineage**")
        st.html(flow(result))
        for check in result["checks"]:
            st.caption(check)
        with st.expander("Cell attributes"):
            st.dataframe([{"Attribute": k, "Value": v} for k, v in cell.items() if k != "cell_id" and v],
                         hide_index=True, width="stretch")
        if not result["levels"]:
            st.warning("This cell has no SQL in the file.")
            return
        st.markdown("**Logic and SQL by level**")
        for tab, item in zip(st.tabs([i["level"] for i in result["levels"]]), result["levels"]):
            with tab:
                a = item["analysis"]
                if a["ok"]:
                    for title, key in (("Common table steps", "steps"), ("Reads", "reads"), ("Joins", "joins"),
                                       ("Filters", "filters"), ("Grouped by", "group_by"), ("Returns", "outputs")):
                        if a[key]:
                            st.markdown(f"**{title}**")
                            st.code("\n".join(a[key]), language="sql", wrap_lines=True)
                else:
                    st.caption(f"Structure not available: {a['error']}")
                with st.expander("Full SQL", expanded=not a["ok"]):
                    st.code(item["sql"], language="sql", wrap_lines=True)
        st.caption("Read from the SQL text; the queries were not run, so equal results across levels are not checked. "
                   f"Order shown: {' → '.join(i['level'] for i in result['levels'])} (report to staging mart).")
