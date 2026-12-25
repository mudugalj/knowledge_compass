"""Render a saved response without re-running retrieval, generation or judging."""

import streamlit as st

from rag_core.bigdata.text2sql import CUT_OFF, split_text, without_repeated_rows
from rag_core.judging import ratings
from rag_core.catalog import ONLINE
from rag_core.tables.storage import ENGINES
from rag_core.local_models import model_name
from rag_core.metadata import cite_label
from rag_core.evidence import ungrounded
from rag_evidence_app.citations import citation_link, display_location, format_answer

DATA_RESULTS = {"sql_table", "csv_large"}
FULL_AFTER = 500  # longer passages are clipped, with the full text one click away


def family_counts(summary, link):
    """Show every family. The preview length applies only to retrieved passages."""
    groups = summary["groups"]
    st.markdown(f"### Dimensions by product family  {link}")
    st.caption("Distinct keys used by XSD-linked cells across all reports. Each family includes its "
               "explicit subcategories. The second count removes PRODUCT, the grouping key.")
    st.dataframe([{"Product family": g["name"], "All keys": g["count"], "Other keys": g["other"],
                   "Cells": g["cells"], "Reports": len(g["reports"])} for g in groups],
                 hide_index=True, width="stretch", height=min(690, 40 + 35 * len(groups)),
                 column_config={"All keys": st.column_config.NumberColumn(help="Includes PRODUCT once per family."),
                                "Other keys": st.column_config.NumberColumn(help="Excludes PRODUCT.")})
    if summary["excluded"]:
        st.caption("Excluded from the full mapping because a schema path was unavailable · " +
                   ", ".join(summary["excluded"]))


def family_sources(summary):
    groups = summary["groups"]
    names = {g["code"]: g for g in groups}
    selected = st.selectbox("Inspect a product family", list(names),
                            format_func=lambda key: names[key]["name"])
    group = names[selected]
    st.caption("One supporting cell per distinct dimension. Sample XML indicates field-path presence only.")
    if group["evidence"]:
        st.dataframe([{"Dimension": item["name"], "Key": item["id"],
                       "Cell": f"{item['report']}!{item['cell']}", "CSV row": item["record"],
                       "Catalogue line": item["catalog_line"], "XSD path": item["xpath"],
                       "Sample XML": "Present" if item["sample_path"] else "Absent"}
                      for item in group["evidence"]], hide_index=True, width="stretch")
    st.text("Reports · " + ", ".join(group["reports"]))
    st.text("Linked sources · " + " · ".join(summary["inputs"].values()))


def friendly(model):
    """Run records store the provider's model id. Show the configured name instead."""
    return next((spec["name"] for spec in ONLINE.values() if spec["model_id"] == model), None) or model_name(model)


VERDICT_COLOURS = {"supported": "green", "partly_supported": "orange"}


def show_judge(judge, name):
    with st.container(border=True, key="judge_panel"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.subheader("Judge evaluation", width="content")
            if judge:
                st.badge(judge["overall"].replace("_", " ").capitalize(),
                         color=VERDICT_COLOURS.get(judge["overall"], "red"))
        st.caption(friendly(name))
        if not judge:
            st.warning("The judge was unavailable for this answer.")
            return
        st.text(judge["rationale"].replace("::", " · "))
        scale = "5 meets the criterion fully · 4 minor gap · 3 material gap · 2 major gaps · 1 fails it"
        scores = list(ratings(judge))
        for column, (label, score, meaning, reason) in zip(st.columns(len(scores), gap="small"), scores):
            with column.container(border=True, height="stretch"):
                st.metric(label, f"{score}/5", help=f"{meaning}\n\n{scale}")
                st.text(reason.replace("::", " · "))
        if judge["correction_required"]:
            st.warning(f"Correction recommended · {judge['likely_issue'].replace('_', ' ')}")
        else:
            st.caption("The judge suggested no correction.")
        for field in ("unsupported_claims", "recommendations"):
            if judge.get(field):
                st.markdown(f"**{field.replace('_', ' ').capitalize()}**")
                for item in judge[field]:
                    st.text("• " + item.replace("::", " · "))
        st.caption("Rated against the selected evidence. These ratings cannot establish completeness.")


def show_query_result(text):
    """A text-to-SQL result as the query plus a table. Other table results stay as text."""
    if not (parsed := split_text(text)):
        st.text(text)
        return
    sql, table, note = parsed
    st.code(sql, language="sql", wrap_lines=True)
    if table:
        st.dataframe(table, hide_index=True, width="stretch")
    if note or not table:
        st.caption(note or "No rows matched.")


def show_passage(row):
    if row["source_connector"] in DATA_RESULTS:
        meta = row["metadata"]
        engine = ENGINES.get(meta.get("engine"), "DuckDB")
        st.caption(" · ".join(filter(None, [engine, meta.get("table", "Direct CSV"),
                                            meta.get("sheet"), meta["operation"].upper()])))
        if summary := meta.get("family_summary"):
            family_sources(summary)
            return
        show_query_result(row["text"])
        if summary := meta.get("dimension_count"):
            st.dataframe([{"Type": dim["type"], "Member record": dim["member_record"],
                           "Section": ref["scope"], "Field": ref["field"], "Reference record": ref["record"],
                           "Other types in group": ", ".join(ref["peers"]) or "—",
                           "Member path": dim["path"], "Field path": ref["path"]}
                          for dim in summary["dimensions"] for ref in dim["references"]],
                         hide_index=True, width="stretch")
        if hit := meta.get("schema"):
            st.text(f"Member value · {hit['value']}\n{hit['kind']} · {hit['owner']} · record {hit['owner_record']}")
            if hit["references"]:
                st.dataframe([{"Section": ref["scope"], "Field": ref["field"],
                               "Other types in group": ", ".join(ref["peers"]) or "—",
                               "Reference record": ref["record"], "Field path": ref["path"]}
                              for ref in hit["references"]], hide_index=True, width="stretch")
        if meta.get("linked_by"):
            st.text("Matched by " + " • ".join(meta["linked_by"]))
        return
    heading = " › ".join(row.get("heading_path", []))
    if heading:
        st.caption(heading)
    if len(row["text"]) > FULL_AFTER:
        st.text(row["text"][:FULL_AFTER] + "…")
        with st.expander("Show full passage"):
            st.text(row["text"])
    else:
        st.text(row["text"])
    if row.get("parent_text") and row["parent_text"] != row["text"]:
        with st.expander("Parent section"):
            st.text(row["parent_text"])


def show_result(record, images):
    evidence = record["evidence"]
    text, cited, unknown = format_answer(record["answer"], evidence)
    text = without_repeated_rows(text, [row["text"] for row in evidence if row["source_connector"] in DATA_RESULTS])
    groups = {}
    for row in evidence:
        groups.setdefault(row["location"], []).append(row)

    st.html('<div class="rag-target" id="answer-top"></div>')
    with st.container(border=True, key="rag_answer"):
        st.subheader("Answer")
        if record.get("dataset"):
            st.text(record['dataset'] if record['dataset'].startswith('Workspace · ') else f"Dataset · {record['dataset']}")
        model_label = "Direct query" if record.get("status") == "calculated" else friendly(record["answer_model"])
        st.caption(f"{model_label} · {len(cited)} of {len(groups)} locations cited")
        hits = [r["metadata"]["schema"] for r in evidence if r.get("metadata", {}).get("schema")]
        if hits:
            st.markdown("**Referenced types in the XSD**")
            st.text(f"{len(hits)} of {hits[0]['total']} matches selected · "
                    f"{sum(len(h['references']) for h in hits)} field references")
            st.caption("These are allowed values and field references in this file. "
                       "Check the reporting instructions to establish which combinations are mandatory.")
        elif record.get("status") == "calculated":
            st.caption("Direct table result · no model arithmetic")
        elif record.get("status") == "extracted":
            st.caption("Verbatim text · check applicability against the controlling specification")
        for index, (location, source_rows) in enumerate(groups.items(), 1):
            row = source_rows[0]
            if summary := row.get("metadata", {}).get("family_summary"):
                family_counts(summary, citation_link(index, row["source_file"], location))
            elif summary := row.get("metadata", {}).get("dimension_count"):
                link = citation_link(index, row["source_file"], location)
                st.markdown(f"### {summary['count']} distinct referenced XSD types  {link}")
                st.text(summary["dimensions"][0]["label"])
                st.caption("Each named XSD type counts once when it allows the exact label or key and a field "
                           "in this schema uses the type. Verify mandatory combinations in the reporting instructions.")
                st.dataframe([{"XSD type": d["type"], "References": len(d["references"]),
                               "Sections": ", ".join(dict.fromkeys(r["scope"] for r in d["references"]))}
                              for d in summary["dimensions"]], hide_index=True, width="stretch")
                st.text(f"{summary['references']} field references across {len(summary['sections'])} sections")
                if summary["peers"]:
                    st.text("Other enumerated types in the same groups · " + ", ".join(summary["peers"]))
            elif hit := row.get("metadata", {}).get("schema"):
                link = citation_link(index, row["source_file"], location)
                st.markdown(f"**{hit['owner']}**  {link}" if hit["owner"].replace("_", "").isalnum()
                            else f"**Schema member**  {link}")
                st.text(hit["label"])
                scopes = list(dict.fromkeys(ref["scope"] for ref in hit["references"]))
                st.text("Sections · " + (", ".join(scopes) or "No direct local field reference found"))
                peers = sorted({t for ref in hit["references"] for t in ref["peers"]})
                if peers:
                    st.text("Other types in these groups · " + ", ".join(peers))
            elif row["source_connector"] in DATA_RESULTS:
                link = citation_link(index, row["source_file"], location, full=True)
                st.markdown(f"**Query result**  {link}")
                show_query_result(row["text"])
        if record.get("status") == "generated" and not cited:
            st.warning("No matching citation. Treat this draft as unverified and inspect the evidence below.")
            with st.expander("Review uncited draft"):
                st.text(record["answer"])
        elif record.get("status") != "calculated":
            st.markdown(text)
        if record.get("status") == "generated" and (unsupported := ungrounded(record["answer"], evidence,
                                                                              record.get("question", ""))):
            st.warning("Not found in the evidence: " + ", ".join(unsupported[:12]) +
                       ". The model may have changed these values. Check them against the query result and sources.")
        if any(CUT_OFF in row["text"] for row in evidence):
            st.warning("A query result was cut off at the row limit. Lists and counts in this answer may be incomplete.")
        if unknown:
            st.warning(f"{len(unknown)} citation(s) could not be matched to the retrieved evidence.")
            with st.expander("Review unmatched citations"):
                for label in sorted(unknown):
                    st.text(display_location(label))
        if cited:
            links = [citation_link(i, rows[0]["source_file"], loc, full=True)
                     for i, (loc, rows) in enumerate(groups.items(), 1) if loc in cited]
            with st.container(key="source_links"):
                st.markdown("**Cited sources**")
                st.markdown(" ".join(links))
            st.caption("Select a number or source to check the evidence for a claim.")
        else:
            st.caption("No citations matched the retrieved sources. Check the passages below.")
    st.markdown("[Trace](#answer-trace) · [Sources & citations](#answer-sources) · [Metrics](#answer-metrics)")
    data = {loc for loc, rows in groups.items() if rows[0]["source_connector"] in DATA_RESULTS}
    if data and not data.intersection(cited):
        st.warning("The answer omitted citations for the table results. Check the rows or calculation below.")
    if record.get("judge_model"):
        show_judge(record.get("judge"), record["judge_model"])

    # A short scrolling strip below the answer. A clicked citation still opens its passage as a side drawer.
    with st.container(border=True, key="source_panel", height=240):
        show_sources(record, groups, cited, images)


def show_sources(record, groups, cited, images):
    st.html('<div class="rag-target" id="answer-sources"></div>')
    st.subheader("Sources")
    evidence = record["evidence"]
    live = sum(row["source_connector"] in DATA_RESULTS for row in evidence)
    static = sum(row.get("chunking_version") == "native-v1" for row in evidence)
    details = [f"{live} table results"] if live else []
    if static:
        details.append(f"{static} static code or schema matches")
    if len(evidence) > live + static:
        details.extend([f"{len(evidence) - live - static} passages from {record['eligible_count']:,} eligible chunks",
                        f"{record['vector_backend']} search"])
    st.caption(" · ".join(details))
    if any(r.get("partial_page") for r in evidence):
        st.caption("Partial matches omit the full page image and parent text to respect your filters.")
    for index, (location, rows) in enumerate(groups.items(), 1):
        with st.container(key=f"passage_{index}"):
            st.html(f'<div class="rag-target" id="evidence-{index}"></div>')
            tag = ":blue-badge[Cited]" if location in cited else ":gray-badge[Retrieved]"
            st.markdown(f"**{index}**  ·  {tag}   ·   [Close · Back to answer](#answer-top)")
            st.markdown(f"**{cite_label(rows[0])}**")
            st.caption(f"{rows[0]['source_file']} · {display_location(location)}")
            for row in rows:
                if row.get("native_locator"):
                    st.text(row["native_locator"])
                show_passage(row)
            if location in images:
                with st.expander("View original PDF page"):
                    st.image(images[location], width="stretch")
            st.divider()
