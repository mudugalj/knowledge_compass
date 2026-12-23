"""Plain-words Markdown for each job, written from the tables, so names, filters and SQL stay exactly as written.

One file per job. Each step is a `##` section, so chunks carry the job and step as their heading trail.
The front matter (module, job, tables read and written) is hidden retrieval metadata, not answer text.
"""

import re

import pandas as pd
import yaml

MAX_LISTED = 40  # computed columns shown per step; the full list is always in the columns table


def _clean(value) -> str:
    return "" if pd.isna(value) else str(value)


def plain(text) -> str:
    """`expr(a == b)` and `col(x).desc()` read better as `a == b` and `x desc`. The tables keep the original."""
    text = re.sub(r"\b(?:expr|col)\((.*?)\)(?=\s|$|,|\.desc|\.asc| OR | AND )", r"\1", _clean(text))
    return text.replace(".desc()", " desc").replace(".asc()", " asc")


def _list(values) -> str:
    return ", ".join(dict.fromkeys(v for v in map(_clean, values) if v))


def source_text(row) -> str:
    where = f" Filter: {row.filter}." if _clean(row.filter) else ""
    how = f"query `{row.query}`" if _clean(row.query) else f"table {row.tables_read}"
    return (f"Source **{row.df}** reads {how} over {row.kind or 'a connection'}"
            f"{' (' + row.driver + ')' if _clean(row.driver) else ''}.{where}")


def step_text(step, columns: pd.DataFrame) -> str:
    kind, name = step.type, step.step
    cols = columns[columns.step == name]
    names = _list(cols.output_column)
    computed = cols[(cols.kind != "col") | cols.is_rename.astype(bool)]
    lines = []
    inputs = _clean(step.inputs).replace("; ", " and ")
    if kind == "join":
        how = (f"{step.join_type} join" if _clean(step.join_type) else "join")
        article = "an" if how[0] in "aeiou" else "a"
        lines.append(f"**{name}** is {article} {how} of {inputs}.")
        if _clean(step.join_condition):
            lines.append(f"Join condition: `{plain(step.join_condition)}`.")
        for label, text in (("left side", step.filter_a), ("right side", step.filter_b), ("rows", step.filter)):
            if _clean(text):
                lines.append(f"Filter on the {label}: `{plain(text)}`.")
    elif kind == "union":
        lines.append(f"**{name}** appends the rows of {inputs}. Columns: {names}.")
    elif kind == "agg":
        lines.append(f"**{name}** aggregates {inputs}" + (f" grouped by {plain(step.group_by)}" if _clean(step.group_by) else "") + ".")
    elif kind == "sql":
        lines.append(f"**{name}** runs SQL over {inputs}.")
        lines.append(f"SQL: `{step.sql}`")
    else:
        lines.append(f"**{name}** maps {inputs}" + (f" keeping rows where `{plain(step.filter)}`" if _clean(step.filter) else "") + ".")
    if len(cols) and kind != "union":
        lines.append(f"Output columns ({len(cols)}): {names}.")
    bullets = [f"- Column **{r.output_column}** is {'renamed from' if r.kind == 'col' else 'computed as'} `{r.expression}`."
               for r in computed.head(MAX_LISTED).itertuples()]
    if len(computed) > MAX_LISTED:
        bullets.append(f"- {len(computed) - MAX_LISTED} more computed columns are in the columns table.")
    if bullets:
        lines.append("\n".join(bullets))
    if _clean(step.sort):
        lines.append(f"Sorted by {plain(step.sort)}.")
    return "\n\n".join(lines)


def job_markdown(job, tables: dict[str, pd.DataFrame]) -> str:
    sel = lambda name: tables[name][(tables[name].module == job.module) & (tables[name].job == job.job)]  # noqa: E731
    sources, steps, columns, io, sequence = sel("sources"), sel("steps"), sel("columns"), sel("tables"), tables["sequence"]
    reads, writes = io[io.role == "read"], io[io.role == "write"]
    order = sequence[sequence.module == job.module].sort_values("position").job.tolist()
    position = f"runs {order.index(job.job) + 1} of {len(order)} in the {job.module} module" if job.job in order else \
        f"is in the {job.module} module (not in its run sequence)"
    kinds = steps.type.value_counts().to_dict()
    meta = {"title": f"Pipeline job {job.job}", "module": job.module, "job": job.job,
            "tables_read": list(dict.fromkeys(reads.table)), "tables_written": list(dict.fromkeys(writes.table))}
    front = ["---", yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip(), "---"]
    summary = (f"Job **{job.job}** {position}. It reads {_list(reads.table) or 'no tables'}, runs {len(steps)} steps "
               f"({', '.join(f'{n} {k}' for k, n in kinds.items())}) and writes {_list(writes.table) or 'no tables'}.")
    if job.variables and job.variables != "{}":
        summary += f" Variables: {job.variables}."
    parts = ["\n".join(front), f"# {job.job} (module {job.module})", summary, "## Sources"]
    parts += [source_text(r) for r in sources.itertuples()]
    for step in steps.itertuples():
        parts += [f"## Step {step.step}", step_text(step, columns)]
    parts += ["## Outputs"] + [f"Step **{r.df}** writes table **{r.table}** as {r.format or 'a table'}"
                               + (f" ({r.mode})" if _clean(getattr(r, "mode", "")) else "") + "." for r in writes.itertuples()]
    return "\n\n".join(parts) + "\n"
