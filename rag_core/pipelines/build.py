"""Turn a folder of pipeline job files into ingest-ready members: SQL tables plus narrated Markdown."""

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .narrate import job_markdown
from .parse import is_job_file
from .tables import TABLES, parse_folder, write_tables

GLOSSARY = """# Pipeline tables: what each column means

A job is one JSON file. Modules are folders. Data flows: source (a table or SQL query) -> steps (map, join, agg, sql, union) -> output table.
Always filter by `module` and `job` when the question names one. Names (steps, columns, tables) are exact, case-sensitive text.

- pipeline_jobs(module, job, run_order, n_sources, n_steps, n_columns, n_outputs, variables, issues): one row per job. run_order is its position in the module's run sequence.
- pipeline_sequence(module, position, job, file_found): the run order of jobs in each module.
- pipeline_sources(module, job, df, kind, driver, url, read_as, query, filter, tables_read): where each source dataframe `df` comes from; `filter` is the WHERE clause of its query.
- pipeline_steps(module, job, step, type, inputs, join_type, join_condition, filter, filter_a, filter_b, group_by, sort, sql): one row per derived dataframe `step`. type is map, join, agg, sql or union. inputs are separated by '; '.
- pipeline_columns(module, job, step, step_type, part, output_column, kind, expression, source_columns, is_rename, input_df): one row per output column of a step. `expression` is the logic. `source_columns` lists upstream `dataframe.column` references separated by '; '. kind is col (pass-through or rename), expr, agg or sql. is_rename is true when a plain column is renamed.
- pipeline_edges(module, job, from_node, to_node, edge_type): the graph. edge_type is reads (table -> source df), input, join_A, join_B, union_A, union_B, or writes (step -> table). Follow edges with a recursive query for lineage and impact.
- pipeline_tables(module, job, table, role, df, format, mode): every table a job reads (role='read') or writes (role='write').

Examples:
- Logic of a column everywhere: SELECT module, job, step, expression, source_columns FROM pipeline_columns WHERE output_column = 'x' ORDER BY module, job
- Jobs that write a table: SELECT DISTINCT module, job FROM pipeline_tables WHERE role = 'write' AND "table" = 'x'
- Count of join steps: SELECT count(*) FROM pipeline_steps WHERE type = 'join'
- Everything upstream of a table: WITH RECURSIVE up(node) AS (SELECT 'x' UNION SELECT e.from_node FROM pipeline_edges e JOIN up ON e.to_node = up.node) SELECT node FROM up
"""


@dataclass
class Artifacts:
    jobs: list[Path] = field(default_factory=list)  # the original JSON files that were recognised
    tables: dict = field(default_factory=dict)  # {table name: csv path}
    documents: list[Path] = field(default_factory=list)  # narrated Markdown, one per job
    n_steps: int = 0
    n_columns: int = 0
    problems: list[str] = field(default_factory=list)


def find_jobs(root: Path) -> list[Path]:
    return [p for p in sorted(Path(root).rglob("*.json")) if is_job_file(p)]


def build(root: Path, out: Path) -> Artifacts:
    """Parse `root`, write tables and narrated Markdown under `out`. Safe to run again."""
    jobs = find_jobs(root)
    result = Artifacts(jobs=jobs)
    if not jobs:
        return result
    tables = parse_folder(Path(root))
    paths = write_tables(tables, out / "tables")
    result.tables = {name: str(path) for name, path in zip(TABLES, paths)}
    docs = out / "docs"
    for job in tables["jobs"].itertuples():
        if pd.isna(job.n_steps):  # the file could not be read
            result.problems.append(f"{job.module}/{job.job}: {job.issues}")
            continue
        target = docs / job.module / f"{job.job}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(job_markdown(job, tables), encoding="utf-8")
        result.documents.append(target)
        if job.issues and isinstance(job.issues, str):
            result.problems.append(f"{job.module}/{job.job}: {job.issues}")
    result.n_steps, result.n_columns = len(tables["steps"]), len(tables["columns"])
    return result
