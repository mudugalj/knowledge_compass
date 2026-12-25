# MAS610 lineage samples: return files, cell_id and XML cells

**Status: sample.** The structure, table names and SQL below are assumptions made so we can build and test now.
When the organisation sends its real return files, check each assumption in [section 6](#6-assumptions-to-confirm)
and change only what differs. The MAS610 documents (Notice, FAQ, Guidelines, forms) stay as they are; the
lineage is an extra source next to them.

## 1. What the organisation will supply

One JSON file per return (for example `B2_2_I.json`). For every cell of that return, the file holds the queries
that build the cell's value, one per layer, from the figure on the form down to the source system:

| Level | Layer | Schema in the samples | What its tables hold |
| --- | --- | --- | --- |
| L4 | Report | `rpt` | One row per return cell, as submitted |
| L3 | Aggregation | `agg` | Balances summed by the return's dimensions |
| L2 | Mapping | `map` | Each record classified into MAS610 terms (deposit type, residency, sector) |
| L1 | Staging | `stg` | Source records cleaned, standardised and converted to SGD |
| L0 | Source | `src` | Records as the source systems hold them |

The levels connect: each level reads the tables of the level below it. The levels and the XML map join on
**cell_id**.

```mermaid
flowchart LR
  subgraph L0[L0 source]
    td[src.cbs_td_account]
    casa[src.cbs_casa_account]
    crm[src.crm_party]
    fx[src.mkt_fx_rate]
  end
  subgraph L1[L1 staging]
    dep[stg.deposit_account]
    party[stg.party]
  end
  subgraph L2[L2 mapping]
    cls[map.deposit_classified]
  end
  subgraph L3[L3 aggregation]
    bal[agg.b2_2_i_balance]
  end
  subgraph L4[L4 report]
    rpt[rpt.b2_2_i]
  end
  td --> dep
  casa --> dep
  fx --> dep
  crm --> party
  dep --> cls
  party --> cls
  cls --> bal
  bal --> rpt
  rpt -- cell_id --> xml[XML cell: element + dimensions]
```

## 2. What is in `data/mas610_lineage`

| Path | What it is |
| --- | --- |
| `returns/B2_2_I.json` | The sample return file: 8 cells, each with L4–L0 queries and its XML cell |
| `source/*.csv` | L0 data: a core banking system's term deposits and current/savings accounts, a CRM's parties, a market data feed's FX rates |
| `reference/*.csv` | The mapping rules (product → deposit type, party → sector) and the report's cell definitions |
| `cell_xml_map.csv` | Every one of the 11,292 taxonomy cells with its cell_id and XML cell |

The records are the knowledge layer's synthetic set (customers C1–C5, deposits D1–D6), renamed into source-system
columns. One closed account (D9, S$999,000) is added on purpose: no level may count it.

Rebuild everything and check every cell:

```bash
python -m prep.mas610_lineage
```

To use the sample in the app, load it as a lineage asset; the lineage assistant can then trace its cells:

```bash
python -m prep.lineage data/mas610_lineage/returns/B2_2_I.json --name mas610-lineage-sample --workspace MAS610
```

## 3. The shape of a return file

```json
{
  "return": "B2_2_I",
  "reporting_date": "2025-01-31",
  "unit": "S$'000",
  "layers": { "L4": {"name": "report", "schema": "rpt"}, "…": "…" },
  "sources":   { "src.cbs_td_account": "source/cbs_td_account.csv", "…": "…" },
  "reference": { "map.ref_party_sector": "reference/ref_party_sector.csv", "…": "…" },
  "pipeline":  { "L1": {"stg.deposit_account": "SELECT … FROM src.cbs_td_account …"}, "L2": {"…": "…"} },
  "cells": [
    {
      "cell_id": "B2_2_I_J9",
      "cell_ref": "B2_2_I!J9",
      "row_label": "Fixed deposits",
      "column_header": "Natural persons > Total",
      "xml_cell": {
        "xml_element": "B2_2_I_NatPersons_Amount",
        "xml_path": "BU_MS610/…/BU_MS610_B2_2_I_x0020_Repeat_x0020_Group/B2_2_I_NatPersons_Amount",
        "xml_context": {"Bk_Deposits": "FixedDeposits", "Bk_OtherCurrencies": "AllCurrencies",
                        "Bk_Residency": "SingaporeResident"},
        "xml_cell_key": "B2_2_I_NatPersons_Amount[Bk_Deposits=FixedDeposits|Bk_OtherCurrencies=AllCurrencies|Bk_Residency=SingaporeResident]"
      },
      "expected_value": 76,
      "queries": { "L4_SQL": "…", "L3_SQL": "…", "L2_SQL": "…", "L1_SQL": "…", "L0_SQL": "…" }
    }
  ]
}
```

- **pipeline** builds the tables of each layer from the layer below. This is the bank's actual data flow.
- **queries** select one cell's slice from each layer's tables. This is what a person reads to trace a cell.

The app's lineage loader already reads this shape. A key such as `L4_SQL`, `L4 query` or `l4-sql` becomes a level,
and a nested block such as `xml_cell` becomes columns.

## 4. One cell through every level: J9 = 76 S$'000

Fixed deposits of resident natural persons, all currencies.

| Level | Query reads | Filter that makes it J9 | Result |
| --- | --- | --- | --- |
| L4 | `rpt.b2_2_i` | `cell_id = 'B2_2_I_J9'` | 76 |
| L3 | `agg.b2_2_i_balance` | FixedDeposits, SingaporeResident, AllCurrencies, NatPersons | 76 (2 records) |
| L2 | `map.deposit_classified` | the same dimensions on each record | D1 SGD 50,000; D2 SGD 26,000 |
| L1 | `stg.deposit_account` + `stg.party` | product FIXED, party INDIVIDUAL, lives in SG | D1, D2 (in SGD) |
| L0 | `src.cbs_td_account` + `src.crm_party` | active, 31 Jan 2025, individual, lives in SG | D1 SGD 50,000; D2 USD 20,000 |

USD 20,000 × 1.30 = SGD 26,000. So J9 = 50 + 26 = 76 S$'000, the same value as the Cell Explainer's metric.

Raj (C2) is an Indian citizen who lives in Singapore. He is resident, so D2 counts in J9. He is not in K9 ("of which
Singapore citizens" = 50), because nationality matters only in that column.

## 5. Checks every cell must pass

`rag_core/lineage/reconcile.py` builds the layers in DuckDB (in memory, from the CSV files) and runs each cell's
five queries:

1. **Same records:** L0, L1 and L2 return the same accounts. A record lost or gained between levels is reported
   with the accounts at each level.
2. **Same amount:** L2, L3 and L4 give the same S$'000.
3. **Expected value:** L4 equals the agreed value (the knowledge layer's `expected.yaml`).
4. **All five levels present.**

A difference is a finding, never rounded away. The first run found a real one. Individuals have no industry code,
the blank was read as NULL, and so the "is financial" flag was NULL. All individuals then dropped out of the
mapping join at L2, so J9 showed 0 instead of 76. Staging now treats a missing code as "not financial".

The tests (`tests/test_mas610_lineage.py`) also check that:

- each layer is built only from the layer below and its own reference tables
- each cell query reads only its own layer
- the closed account never appears
- a deliberately broken mapping is caught
- the app's loader and tracer read the file
- every taxonomy cell has exactly one cell_id and an XML cell

Current result: all 8 sample cells match (J9 76, K9 50, J20 50, J10 10, H9 500, H30 100, H31 30, B9 0).

## 6. Assumptions to confirm

| # | Assumption in the samples | Why we chose it | Confirm with the organisation |
| --- | --- | --- | --- |
| A1 | **cell_id = `<return>_<template cell>`**, e.g. `B2_2_I_J9`; `cell_ref` = `B2_2_I!J9` | Readable, unique, and fits the taxonomy's report + cell | Their real cell_id format. If it differs, only the `cell_id()` function changes |
| A2 | **One file per return**, holding all its cells | As described | File naming, and whether a cell can appear in two files |
| A3 | **An XML cell = element + every dimension member.** In the XML, a cell is one repeat-group record: the dimension members as sibling elements, then the amount | J9, J20 and H30 all use `B2_2_I_NatPersons_Amount` and differ only in dimensions, so the element alone is not enough | The submission XML's real layout (from the XSD and a sample submission) |
| A4 | **L0 source systems:** core banking (term deposits; current and savings accounts), CRM (parties), market data (FX) | Typical bank landscape | System names, tables and columns |
| A5 | **Levels:** L4 report, L3 aggregation, L2 mapping, L1 staging, L0 source; each reads only the level below plus its own reference tables | As described by you | Whether a level can skip one (for example L3 reading L1) |
| A6 | **Mapping rules are tables** (product → Bk_Deposits, party type + industry → sector), held at L2 | Rules can be reviewed and versioned like data | Where their mapping rules live |
| A7 | **Residency = country of residence**; nationality is used only for "of which Singapore citizens" | MAS FAQ (3 Dec 2024) and Guidelines; same as the knowledge layer | Their residency field and its source |
| A8 | **Element + dimensions is unique within a return**, except 9 known pairs in D4_I (e.g. N242/N250, R242/R250), flagged `unique = false` in `cell_xml_map.csv` | Taxonomy check: 11,292 cells, 18 in shared pairs | How they tell those pairs apart in the XML |
| A9 | **Amounts:** L0 in account currency; L1 converts with the month-end mid rate; L3 sums in SGD; L4 rounds to S$'000 | Matches the form's unit | Rate source, rate type and rounding rule (round each cell or round the total) |
| A10 | **Only active accounts** (`acct_status = 'A'`) at the reporting date | Common practice | Their status codes and the treatment of accounts closed during the month |
| A11 | **Empty cells report 0** (L4 left-joins the cell definitions) | A missing cell and a zero cell should look different in the data | Whether they submit 0 or omit the element |
| A12 | **SQL dialect:** standard SQL that DuckDB can run | Lets us run and reconcile locally | Their engine (Oracle, SQL Server, Spark …); dialect differences may need translating |

## 7. When the real files arrive

1. Load one return with `prep.lineage` and compare its keys with section 3. The loader accepts the level keys as
   they are; note any keys it does not recognise.
2. Recheck A1 and A3 first: everything joins on cell_id and the XML cell key.
3. If they send sample data or row counts per level, run the same reconciliation (section 5) on their queries.
   Without data, the tracer still reads and explains the SQL, but it cannot check amounts.
4. Replace the assumptions here with what was confirmed, and keep the samples as a regression test.
