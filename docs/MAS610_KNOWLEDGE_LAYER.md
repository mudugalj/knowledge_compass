# MAS610 knowledge layer: how it works

Written for people who use, review or extend the Cell Explainer. The design and the reasons behind it are in
[MAS610_CELL_AGENT.md](MAS610_CELL_AGENT.md). The source brief is `mas610-semantic-context.md`.

Labels, as in the brief: **[MAS]** from MAS documents, **[EXAMPLE]** invented for illustration, **[TODO]** not yet
known. Nothing marked [EXAMPLE] or [TODO] is a fact.

Everything here is deterministic: DuckDB and files. No model runs, and no model computes or writes SQL for a figure.

## Data flow

```mermaid
flowchart LR
    Q(["Question about a cell"]) --> FC
    subgraph T["① Taxonomy"]
        TX[("taxonomy.parquet<br/>template_formulas.parquet")]
        FC["find_cell<br/>labels or address → cell"]
    end
    subgraph O["② Ontology"]
        ON[("ontology.yaml<br/>rules R1–R6, R2a + sources")]
        GD["get_definition<br/>meaning, rules, totals fed"]
    end
    subgraph S["③ Semantic layer"]
        MR[("metrics.yaml<br/>metric registry + cell map")]
        BK[("synthetic/*.csv [EXAMPLE]<br/>customers, deposits, fx_rates")]
        GV["get_cell_value<br/>SQL built from registry,<br/>run by DuckDB"]
    end
    subgraph K["④ Facts graph"]
        NE[("DuckDB nodes, edges")]
        GL["get_lineage<br/>deposits → customers,<br/>names masked"]
    end
    TX --> FC --> GD
    ON --> GD
    TX --> GV
    MR --> GV
    BK --> GV
    GV -. "same filters, same metric" .-> NE
    ON --> NE
    BK --> NE
    NE --> GL
    GD --> A(["Evidence rows for the answer:<br/>cell · rule source · metric + status · report date"])
    GV --> A
    GL --> A
```

## Files

| File | What it holds |
| --- | --- |
| `rag_core/knowledge/taxonomy.py` | `find_cell`: forgiving label matching and address lookup over `data/mas610/reference/taxonomy.parquet` |
| `rag_core/knowledge/ontology.py` | `get_definition`: rules matched to a cell by dimension, with sources; formula cells it feeds |
| `rag_core/knowledge/semantic.py` | `get_cell_value`, `verify`: SQL built from the registry, checks, exception list |
| `rag_core/knowledge/graph.py` | `build_graph`, `get_lineage`, `write_graph`: the nodes and edges tables |
| `rag_core/knowledge/tools.py` | One agent tool per function, returning pinned evidence rows inside a tracing span |
| `data/mas610_kl/ontology.yaml` | Concepts, relationships, documents, rules R1–R6 and R2a with location, quote, effective date, provenance, `reviewed: false` |
| `data/mas610_kl/metrics.yaml` | Metric registry (`deposit_balance_sgd_thousand`, status **draft**, owner **TODO**), a known-wrong variant kept as a negative test, and the cell map for `B2_2_I` |
| `data/mas610_kl/synthetic/` | [EXAMPLE] `customers.csv`, `deposits.csv`, `fx_rates.csv` (brief section 8, plus Siti: works in Singapore, lives in Johor), `manifest.yaml` (`synthetic: true`), `expected.yaml` (agreed results) |
| `data/mas610_kl/facts.duckdb` | A saved copy of the graph (`python -m rag_core.knowledge.graph`). The tools build their own copy in memory. |
| `data/mas610_kl/agent_draft.json` | Draft Cell Explainer agent. Kept out of `data/agents` so it is not active yet. |
| `tests/test_knowledge.py` | The nine pilot tests plus find_cell, definitions, lineage, masking and tool rows |

## The tools

**`find_cell(form, row, column, table)`**, also `find_cell(address="B2_2_I J9")` or `find_cell(query="…")`.
Words are matched without case, plurals or hyphens: "B2 Annex 2", "Annex 2 Part I", "fixed", "natural persons",
"residents, all currencies", "Singapore dollar". Each label must contain every word given, and the label with the
fewest extra words wins. So "natural persons" picks *Natural persons > Total*, and *of which Singapore Citizens* is
picked only when "citizens" is asked for. If more than one cell is left, the result is `ambiguous`, with the
candidates and the detail that would tell them apart. It never guesses.
Pilot: B2 Annex 2 · fixed · natural persons · residents all currencies → `B2_2_I!J9`; Singapore dollar → `B2_2_I!J20`.
Both have XML element `B2_2_I_NatPersons_Amount` [MAS].

**`get_definition(cell_id)`** returns the taxonomy facts, the filters the cell stands for, and every rule whose
`applies_to` matches those filters (deposit type, residency, counterparty type, currency), each with its sources. A
later, more specific source comes straight after the rule it refines: **R2a** (FAQ 3 Dec 2024, Appendix A1 Annex-1
Q15, FAQ page 8: residency is where the person lives, not where they work or earn) follows **R2**. It also lists the
formula cells that use the cell: J9 feeds N9 (row total) and J14 (column total). A total such as N9 returns its
formula and inputs.

**`get_cell_value(cell_id, report_date)`** reads the cell's filters from the cell map, takes the metric from the
registry, builds the SQL and runs it in DuckDB over the tables named in `manifest.yaml`. The result has the value,
the SQL (with and without parameters), the metric status and any warnings. Guards:

- a deposit with no FX rate for its currency and date raises `FxRateMissing`. It is never dropped. The SGD row with rate 1 is required.
- a deposit with no customer record raises `DataQualityError`.
- a missing or unknown residency puts the record on the `exceptions` list, marks the result incomplete, and never defaults it.
- a metric that is not `certified` runs only on data whose manifest says `synthetic: true`, and the result says so.
  On other data it raises `MetricNotCertified`.
- there is no parameter for SQL. The only choice is a metric name from the registry.

**`get_lineage(cell_id, report_date, mask=True)`** reads the `CONTRIBUTES_TO` edges of the facts graph. The edges
are computed with the same filters and the metric's `record_amount`, so the contributions add up to the cell value
(`matches: true`). Customer names are masked unless `mask=False`. Every node and edge has a source, effective date,
version and provenance: *extracted*, *inferred* or *confirmed*.

**Evidence rows.** `tools.py` wraps each function as `find_cell_tool`, `get_definition_tool`, `get_cell_value_tool`
and `get_lineage_tool`. Each returns rows in the app's evidence format (`source_type` and `source_connector`
`sql_table`, `metadata.operation`), pinned to a checksum of the files read, inside a `knowledge.<tool>` tracing span.
`run_tool(name, text)` runs the same tools from one line of text, for the agent harness (task KL-6).

## Pilot results [EXAMPLE data, 1 USD = 1.30 SGD, report date 2025-01-31]

| Cell | Meaning | Value (S$'000) | Deposits |
| --- | --- | --- | --- |
| B2_2_I!J9 | Fixed · natural persons · residents · all currencies | 76 | D1 (Mei), D2 (Raj) |
| B2_2_I!J20 | Same, Singapore dollar table | 50 | D1 |
| B2_2_I!J10 | Savings · natural persons · residents | 10 | D3 |
| B2_2_I!H30 | Fixed · natural persons · non-residents (column H in that table) | 100 | D4 (John) |
| B2_2_I!H9 | Fixed · non-financial corporates · residents | 500 | D5 |
| B2_2_I!H31 | Savings · natural persons · non-residents | 30 | D6 (Siti, lives in Johor) |
| B2_2_I!J9 with nationality as residency | the known-wrong variant | 50 | flagged as not matching 76 |

## Extending to another cell

1. **Same form, another cell.** Usually nothing to do: the `B2_2_I` cell map covers every row, column and table by
   taxonomy codes. Add the expected value to `expected.yaml` and a test. Exception: *of which Singapore Statutory
   Boards* (column G) is a **[TODO]** until we know how the bank flags statutory boards.
2. **Another form.** Add a `cell_maps.<report>` entry in `metrics.yaml`. Map rows, columns and tables to bank codes,
   using the taxonomy dimension codes and XML elements of that form (`find_cell` and `get_definition` show them).
   Name the metric it uses. If the measure is new, add a metric with `status: draft` and `owner: TODO`.
3. **Rules.** Add rules to `ontology.yaml`, each with `applies_to`, `forms`, at least one source (document, location,
   page) and `effective_date`. Set `provenance: extracted`, or `inferred` if derived, and `reviewed: false`. Quote
   the exact sentence when the document is in our corpus. A test checks every quote word for word against the
   Markdown. Use `refines:` for a later source that narrows an earlier rule.
4. **Real data.** Point `data_dir` at a folder with its own `manifest.yaml` (`synthetic: false`). Only a metric that
   a person has moved to `certified` will then produce a figure.

## Open items

| Item | Status |
| --- | --- |
| R1, R3, R4 wording (B2 instruction notes, Appendix A1 Annex 1): those appendices are not in our document set | **[TODO]** verify against the published Notice |
| Sign-off on R1–R6 and R2a (`reviewed: false` everywhere) | **[TODO]** regulatory reporting |
| Metric certification and owner (`status: draft`, `owner: TODO`) | **[TODO]** |
| Bank codes for deposit and counterparty types (`FIXED`, `NATURAL_PERSON`, …) | **[EXAMPLE]**, replace with the real ones |
| Approved FX source and rounding rule (values are returned unrounded) | **[TODO]** finance |
| MAS validation rules for B2_2_I: none in our taxonomy | **[TODO]** |
| How statutory boards are flagged (column G) | **[TODO]** |
