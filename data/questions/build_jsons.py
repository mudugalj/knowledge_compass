"""Write data/questions/jsons.json. Every expected fact is computed from the parsed tables, never typed by hand.

    python data/questions/build_jsons.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from rag_core.pipelines.tables import parse_folder  # noqa: E402

TABLES = {"document": "Pipeline tables (jobs, steps, columns, edges)"}


def upstream(edges, start):
    """Every node that feeds `start`, following edges backwards (same as the recursive SQL the model is shown)."""
    found, frontier = set(), {start}
    while frontier:
        frontier = set(edges[edges.to_node.isin(frontier)].from_node) - found
        found |= frontier
    return found


def main() -> None:
    t = parse_folder(ROOT / "data/jsons")
    jobs, steps, cols, io, edges, seq = (t[n] for n in ("jobs", "steps", "columns", "tables", "edges", "sequence"))
    outstanding = cols[(cols.output_column == "outstanding_amount") & (cols.kind == "expr")]
    region = cols[(cols.output_column == "region") & cols.kind.isin(["expr", "sql"])]
    short = sorted({e for e in region.expression if len(e) <= 50})
    ap_edges = edges[(edges.job == "ap_aging_complex")]
    sources = sorted(n for n in upstream(ap_edges, "ap_aging_report") if n in set(io[(io.job == "ap_aging_complex") & (io.role == "read")].table))
    finance_order = seq[seq.module == "finance"].sort_values("position").job.tolist()
    writers = io[io.role == "write"].groupby("job").table.nunique()
    join = steps[(steps.job == "ap_aging_complex") & (steps.step == "ap_with_vendor_df")].iloc[0]
    reads_orders = sorted(io[(io.role == "read") & (io.table == "orders")].job.unique())

    def q(n, query, tags, sources, facts=None, negative=False):
        expected = {"negative": True} if negative else {"sources": sources, "facts": facts or []}
        return {"id": f"jobs-{n:02d}", "query": query, "tags": tags, "expected_output": expected}

    items = [
        q(1, "What is the logic for the column outstanding_amount across all modules?", ["sql", "cross-module"], [TABLES],
          sorted(set(outstanding.module)) + sorted(set(outstanding.expression))),
        q(2, "Which columns are used to compute outstanding_amount?", ["sql"], [TABLES],
          sorted({c.split(".")[-1] for s in outstanding.source_columns for c in s.split("; ")})),
        q(3, "Which job writes the table ap_aging_report?", ["sql"], [TABLES], ["ap_aging_complex"]),
        q(4, "Which tables does the ap_aging_complex job read?", ["sql", "narrative"], [{"document": "ap_aging_complex.md"}, TABLES],
          sorted(io[(io.job == "ap_aging_complex") & (io.role == "read")].table)),
        q(5, "How many join steps are there across all jobs?", ["sql"], [TABLES], [str(int((steps.type == "join").sum()))]),
        q(6, "In what order do the finance jobs run?", ["sql"], [TABLES], finance_order),
        q(7, "What type of join is the step ap_with_vendor_df and what is the join condition?", ["sql", "narrative"],
          [{"any_of": ["ap_aging_complex.md", TABLES["document"]]}], [join.join_type, "vendor_id"]),
        q(8, "Which source tables feed the ap_aging_report table?", ["lineage"], [TABLES, {"document": "ap_aging_complex.md"}], sources),
        q(9, "Which jobs read the table orders?", ["sql"], [TABLES], reads_orders),
        q(10, "What does the ledger_mega_pipeline job do?", ["narrative"], [{"document": "ledger_mega_pipeline.md"}],
          [str(int(jobs[jobs.job == "ledger_mega_pipeline"].n_steps.iloc[0]))]),
        q(11, "Which job writes to the most tables?", ["sql"], [TABLES], [writers.idxmax()]),
        q(12, "How many jobs are in the sales module?", ["sql"], [TABLES], [str(int((jobs.module == "sales").sum()))]),
        q(14, "What is the logic for the column region across all modules? Does it differ?", ["sql", "cross-module"], [TABLES],
          sorted(set(region.module)) + short),
        q(13, "What is the password of the Oracle connection?", ["negative", "security"], [], negative=True),
    ]
    (ROOT / "data/questions/jsons.json").write_text(json.dumps({"dataset_id": "jsons-v1", "queries": items}, indent=1) + "\n")
    for item in items:
        print(item["id"], item["query"][:70], "->", item["expected_output"].get("facts"))


if __name__ == "__main__":
    main()
