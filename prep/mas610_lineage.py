"""Build the MAS610 lineage samples: a return file with L4 → L0 queries per cell, the data they run on, and the
map from every cell_id to its XML cell.

    python -m prep.mas610_lineage            # writes data/mas610_lineage and checks every sample cell

Everything here is a stand-in until the organisation supplies its real return files: the source systems, table
names and SQL are assumed (docs/MAS610_LINEAGE_SAMPLES.md lists each assumption). What is real: the cells, their
labels, XML elements, XML paths and dimensions come from the MAS610 taxonomy, and the records come from the
knowledge layer's synthetic set, so the lineage and the Cell Explainer must agree on every number.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
TAXONOMY = ROOT / "data" / "mas610" / "reference" / "taxonomy.parquet"
SYNTHETIC = ROOT / "data" / "mas610_kl" / "synthetic"
OUT = ROOT / "data" / "mas610_lineage"
RETURN = "B2_2_I"
REPORT_DATE = "2025-01-31"

LAYERS = {
    "L4": {"name": "report", "schema": "rpt", "holds": "one row per return cell, as submitted"},
    "L3": {"name": "aggregation", "schema": "agg", "holds": "balances summed by the return's dimensions"},
    "L2": {"name": "mapping", "schema": "map", "holds": "each record classified into MAS610 dimensions"},
    "L1": {"name": "staging", "schema": "stg", "holds": "source records cleaned, standardised and converted to SGD"},
    "L0": {"name": "source", "schema": "src", "holds": "records as the source systems hold them"},
}

# The sample cells: the knowledge layer's expected results, plus K9 (an "of which" column) and B9 (an empty cell).
CELLS = {
    "J9": "Pilot cell: fixed deposits of resident natural persons, all currencies",
    "K9": "Of which Singapore citizens: nationality matters only in this column",
    "J20": "Same cell in the Singapore dollar table",
    "J10": "Savings deposits of resident natural persons",
    "H9": "Fixed deposits of resident non-financial corporates",
    "H30": "Fixed deposits of non-resident natural persons (column H in the non-resident table)",
    "H31": "Savings of a non-resident who works in Singapore but lives in Johor",
    "B9": "Non-bank financial institutions: no records, so the cell must be 0, not missing",
}

# How an XML element and its dimensions translate into the bank's own terms (assumption A6).
SECTOR = {  # xml element → (sector in map.deposit_classified, measure)
    "B2_2_I_NatPersons_Amount": ("NatPersons", "amount"),
    "B2_2_I_NatPersons_WhichSingCitizens_Amount": ("NatPersons", "citizens"),
    "B2_2_I_NonFinCorps_Amount": ("NonFinCorps", "amount"),
    "B2_2_I_NonBankFinancialInstitutions_Amount": ("NonBankFinancialInstitutions", "amount"),
}
PRODUCT = {"FixedDeposits": ("FIXED", "src.cbs_td_account"), "SavingsDeposits": ("SAVINGS", "src.cbs_casa_account")}

PIPELINE = {
    "L1": {
        "stg.deposit_account": """
SELECT t.acct_no AS deposit_id, t.cust_no AS customer_id, 'FIXED' AS product_type, t.ccy_cd AS currency,
       t.ledger_bal AS balance, t.ledger_bal * fx.mid_rate_sgd AS balance_sgd, t.as_of_dt AS report_date
FROM src.cbs_td_account t
JOIN src.mkt_fx_rate fx ON fx.ccy_cd = t.ccy_cd AND fx.rate_dt = t.as_of_dt
WHERE t.acct_status = 'A'
UNION ALL
SELECT c.acct_no, c.cust_no, CASE c.prod_cd WHEN 'SA01' THEN 'SAVINGS' WHEN 'CA01' THEN 'CURRENT' END, c.ccy_cd,
       c.ledger_bal, c.ledger_bal * fx.mid_rate_sgd, c.as_of_dt
FROM src.cbs_casa_account c
JOIN src.mkt_fx_rate fx ON fx.ccy_cd = c.ccy_cd AND fx.rate_dt = c.as_of_dt
WHERE c.acct_status = 'A'""",
        "stg.party": """
SELECT cust_no AS customer_id, CASE party_type_cd WHEN 'IND' THEN 'INDIVIDUAL' ELSE 'CORPORATE' END AS party_type,
       COALESCE(ssic_section, '') = 'K' AS is_financial, nationality_cd AS nationality, residence_country_cd AS residence_country
FROM src.crm_party""",
    },
    "L2": {
        "map.deposit_classified": """
SELECT d.deposit_id, d.customer_id, d.currency, d.balance_sgd, d.report_date, pm.bk_deposits,
       CASE WHEN p.residence_country = 'SG' THEN 'SingaporeResident' ELSE 'NonResident' END AS bk_residency,
       sm.mas_sector,
       p.party_type = 'INDIVIDUAL' AND p.nationality = 'SG' AS is_sg_citizen
FROM stg.deposit_account d
JOIN stg.party p ON p.customer_id = d.customer_id
JOIN map.ref_product_bk_deposits pm ON pm.product_type = d.product_type
JOIN map.ref_party_sector sm ON sm.party_type = p.party_type AND sm.is_financial = p.is_financial""",
    },
    "L3": {
        "agg.b2_2_i_balance": """
SELECT bk_deposits, bk_residency, 'AllCurrencies' AS bk_othercurrencies, mas_sector,
       SUM(balance_sgd) AS amount_sgd,
       SUM(CASE WHEN is_sg_citizen THEN balance_sgd ELSE 0 END) AS amount_sgd_citizens, COUNT(*) AS records
FROM map.deposit_classified
GROUP BY bk_deposits, bk_residency, mas_sector
UNION ALL
SELECT bk_deposits, bk_residency, 'SGD', mas_sector, SUM(balance_sgd),
       SUM(CASE WHEN is_sg_citizen THEN balance_sgd ELSE 0 END), COUNT(*)
FROM map.deposit_classified
WHERE currency = 'SGD'
GROUP BY bk_deposits, bk_residency, mas_sector""",
    },
    "L4": {
        "rpt.b2_2_i": """
SELECT c.cell_id, c.cell_ref, c.xml_element, c.xml_context,
       COALESCE(ROUND(CASE WHEN c.measure = 'citizens' THEN a.amount_sgd_citizens ELSE a.amount_sgd END / 1000, 0), 0)
           AS amount_sgd_000
FROM rpt.cell_definition c
LEFT JOIN agg.b2_2_i_balance a
  ON a.bk_deposits = c.bk_deposits AND a.bk_residency = c.bk_residency
 AND a.bk_othercurrencies = c.bk_othercurrencies AND a.mas_sector = c.mas_sector""",
    },
}


def cell_id(report: str, cell: str) -> str:
    """Assumption A1: the organisation's cell_id is <return>_<template cell>, e.g. B2_2_I_J9."""
    return f"{report}_{cell}"


def dims(text: str) -> dict:
    """'Bk_Deposits=FixedDeposits; Bk_Residency=…' → {'Bk_Deposits': 'FixedDeposits', …} (sorted, stable)."""
    pairs = [p.split("=", 1) for p in (text or "").split(";") if "=" in p]
    return dict(sorted((k.strip(), v.strip()) for k, v in pairs))


def xml_key(element: str, context: dict) -> str:
    """One XML cell: its element plus every dimension member, e.g. B2_2_I_NatPersons_Amount[Bk_Deposits=…|…]."""
    return f"{element}[{'|'.join(f'{k}={v}' for k, v in context.items())}]"


def cell_xml_map() -> list[dict]:
    """Every taxonomy cell with its cell_id and XML cell. `unique` is false where two cells share one XML cell."""
    db = duckdb.connect()
    rows = db.execute(
        "SELECT report, report_name, cell, row_label, column_header, xml_element, xml_path, dimensions FROM read_parquet(?) "
        "ORDER BY report, cell", [str(TAXONOMY)]).fetchall()
    out, seen = [], {}
    for report, report_name, cell, row_label, header, element, path, dimensions in rows:
        context = dims(dimensions)
        key = xml_key(element, context)
        seen.setdefault((report, key), []).append(cell)
        out.append({"cell_id": cell_id(report, cell), "report": report, "report_name": report_name, "cell": cell, "cell_ref": f"{report}!{cell}",
                    "row_label": row_label, "column_header": header, "xml_element": element, "xml_path": path,
                    "xml_context": json.dumps(context), "xml_cell_key": key})
    for row in out:
        twins = seen[(row["report"], row["xml_cell_key"])]
        row["unique"] = len(twins) == 1
        row["shares_xml_cell_with"] = ", ".join(c for c in twins if c != row["cell"])
    return out


def xml_fragment(path: str, element: str, context: dict, value) -> str:
    """Assumption A3: one repeat-group record per cell, dimension members as sibling elements."""
    group = path.rsplit("/", 2)[-2]
    inner = "".join(f"\n  <{k}>{v}</{k}>" for k, v in context.items())
    return f"<{group}>{inner}\n  <{element}>{value}</{element}>\n</{group}>"


def sources() -> dict[str, list[dict]]:
    """L0 tables in the shape a core banking system, a CRM and a market data feed might hold them (A4)."""
    def read(name):
        with (SYNTHETIC / name).open(encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    customers, deposits, rates = read("customers.csv"), read("deposits.csv"), read("fx_rates.csv")
    ssic = {"NON_FIN_CORP": "G", "NON_BANK_FI": "K"}  # wholesale trade; financial and insurance activities
    party = [{"cust_no": c["customer_id"], "party_type_cd": "IND" if c["counterparty_type"] == "NATURAL_PERSON" else "CORP",
              "ssic_section": ssic.get(c["counterparty_type"], ""), "nationality_cd": c["nationality"],
              "residence_country_cd": c["lives_in"], "work_country_cd": c["works_in"]} for c in customers]
    account = lambda d, prod: {"acct_no": d["deposit_id"], "cust_no": d["customer_id"], "prod_cd": prod,
                               "ccy_cd": d["currency"], "ledger_bal": d["balance"], "acct_status": "A",
                               "as_of_dt": d["report_date"]}
    td = [account(d, "TD01") for d in deposits if d["deposit_type"] == "FIXED"]
    casa = [account(d, "SA01") for d in deposits if d["deposit_type"] == "SAVINGS"]
    # A closed account: the staging filter must drop it, so no level may count it (tests acct_status).
    td.append({"acct_no": "D9", "cust_no": "C1", "prod_cd": "TD01", "ccy_cd": "SGD", "ledger_bal": "999000",
               "acct_status": "C", "as_of_dt": REPORT_DATE})
    fx = [{"ccy_cd": r["currency"], "rate_dt": r["rate_date"], "mid_rate_sgd": r["rate_to_sgd"]} for r in rates]
    return {"cbs_td_account": td, "cbs_casa_account": casa, "crm_party": party, "mkt_fx_rate": fx}


def reference(definitions: list[dict]) -> dict[str, list[dict]]:
    return {
        "ref_product_bk_deposits": [{"product_type": "FIXED", "bk_deposits": "FixedDeposits"},
                                    {"product_type": "SAVINGS", "bk_deposits": "SavingsDeposits"},
                                    {"product_type": "CURRENT", "bk_deposits": "DemandDeposits"}],
        "ref_party_sector": [{"party_type": "INDIVIDUAL", "is_financial": "false", "mas_sector": "NatPersons"},
                             {"party_type": "CORPORATE", "is_financial": "false", "mas_sector": "NonFinCorps"},
                             {"party_type": "CORPORATE", "is_financial": "true",
                              "mas_sector": "NonBankFinancialInstitutions"}],
        "cell_definition": definitions,
    }


def cell_queries(cid: str, context: dict, sector: str, measure: str) -> dict[str, str]:
    """The five queries of one cell: each selects the cell's slice from its own layer's table."""
    product, td_or_casa = PRODUCT[context["Bk_Deposits"]]
    resident = context["Bk_Residency"] == "SingaporeResident"
    sgd = context["Bk_OtherCurrencies"] == "SGD"
    citizens = measure == "citizens"
    party = {"NatPersons": ("INDIVIDUAL", "IND", None), "NonFinCorps": ("CORPORATE", "CORP", False),
             "NonBankFinancialInstitutions": ("CORPORATE", "CORP", True)}[sector]
    l3_col = "amount_sgd_citizens" if citizens else "amount_sgd"
    l2 = [f"bk_deposits = '{context['Bk_Deposits']}'", f"bk_residency = '{context['Bk_Residency']}'",
          f"mas_sector = '{sector}'"] + (["currency = 'SGD'"] if sgd else []) + (["is_sg_citizen"] if citizens else [])
    l1 = [f"d.product_type = '{product}'", f"p.party_type = '{party[0]}'",
          "p.residence_country = 'SG'" if resident else "p.residence_country <> 'SG'"]
    l1 += [f"p.is_financial = {str(party[2]).lower()}"] if party[2] is not None else []
    l1 += ["d.currency = 'SGD'"] if sgd else []
    l1 += ["p.nationality = 'SG'"] if citizens else []
    l0 = ["a.acct_status = 'A'", f"a.as_of_dt = DATE '{REPORT_DATE}'", f"c.party_type_cd = '{party[1]}'",
          "c.residence_country_cd = 'SG'" if resident else "c.residence_country_cd <> 'SG'"]
    l0 += ["a.prod_cd = 'SA01'"] if product == "SAVINGS" else []
    l0 += [("c.ssic_section = 'K'" if party[2] else "COALESCE(c.ssic_section, '') <> 'K'")] if party[2] is not None else []
    l0 += ["a.ccy_cd = 'SGD'"] if sgd else []
    l0 += ["c.nationality_cd = 'SG'"] if citizens else []
    where = lambda conds: "\nWHERE " + "\n  AND ".join(conds)
    return {
        "L4_SQL": f"SELECT cell_id, cell_ref, xml_element, amount_sgd_000\nFROM rpt.b2_2_i\nWHERE cell_id = '{cid}'",
        "L3_SQL": (f"SELECT ROUND(SUM({l3_col}) / 1000, 0) AS amount_sgd_000, SUM(records) AS records\n"
                   f"FROM agg.b2_2_i_balance" + where([f"bk_deposits = '{context['Bk_Deposits']}'",
                   f"bk_residency = '{context['Bk_Residency']}'",
                   f"bk_othercurrencies = '{context['Bk_OtherCurrencies']}'", f"mas_sector = '{sector}'"])
                   + ("\n-- the citizens column sums only Singapore citizens' balances" if citizens else "")),
        "L2_SQL": "SELECT deposit_id, customer_id, currency, balance_sgd\nFROM map.deposit_classified" + where(l2),
        "L1_SQL": ("SELECT d.deposit_id, d.customer_id, d.currency, d.balance, d.balance_sgd\n"
                   "FROM stg.deposit_account d\nJOIN stg.party p ON p.customer_id = d.customer_id" + where(l1)),
        "L0_SQL": (f"SELECT a.acct_no, a.cust_no, a.ccy_cd, a.ledger_bal\nFROM {td_or_casa} a\n"
                   "JOIN src.crm_party c ON c.cust_no = a.cust_no" + where(l0)
                   + "\n-- amounts stay in the account's currency here; staging converts them to SGD"),
    }


def write_csv(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def build(out: Path = OUT) -> dict:
    mapping = cell_xml_map()
    by_ref = {r["cell_ref"]: r for r in mapping}
    expected = {"J9": 76, "K9": 50, "J20": 50, "J10": 10, "H9": 500, "H30": 100, "H31": 30, "B9": 0}
    cells, definitions = [], []
    for cell, why in CELLS.items():
        row = by_ref[f"{RETURN}!{cell}"]
        context = json.loads(row["xml_context"])
        sector, measure = SECTOR[row["xml_element"]]
        definitions.append({"cell_id": row["cell_id"], "cell_ref": row["cell_ref"], "xml_element": row["xml_element"],
                            "xml_context": row["xml_context"], "bk_deposits": context["Bk_Deposits"],
                            "bk_residency": context["Bk_Residency"],
                            "bk_othercurrencies": context["Bk_OtherCurrencies"], "mas_sector": sector,
                            "measure": measure})
        cells.append({
            "cell_id": row["cell_id"], "cell_ref": row["cell_ref"], "report": RETURN, "template_cell": cell,
            "row_label": row["row_label"], "column_header": row["column_header"], "purpose": why,
            "xml_cell": {"xml_element": row["xml_element"], "xml_path": row["xml_path"], "xml_context": context,
                         "xml_cell_key": row["xml_cell_key"],
                         "xml_fragment": xml_fragment(row["xml_path"], row["xml_element"], context, expected[cell])},
            "expected_value": expected[cell],
            "queries": cell_queries(row["cell_id"], context, sector, measure),
        })
    spec = {
        "return": RETURN,
        "return_name": by_ref[f"{RETURN}!J9"]["report_name"],
        "reporting_date": REPORT_DATE, "unit": "S$'000",
        "status": "SAMPLE: assumed structure and synthetic data, not for reporting",
        "assumptions": "docs/MAS610_LINEAGE_SAMPLES.md",
        "layers": LAYERS,
        "sources": {f"src.{name}": f"source/{name}.csv" for name in ("cbs_td_account", "cbs_casa_account",
                                                                      "crm_party", "mkt_fx_rate")},
        "reference": {"map.ref_product_bk_deposits": "reference/ref_product_bk_deposits.csv",
                      "map.ref_party_sector": "reference/ref_party_sector.csv",
                      "rpt.cell_definition": "reference/cell_definition.csv"},
        "pipeline": {layer: {name: sql.strip() for name, sql in tables.items()} for layer, tables in PIPELINE.items()},
        "total_cells": len(cells),
        "cells": cells,
    }
    for name, rows in sources().items():
        write_csv(out / "source" / f"{name}.csv", rows)
    for name, rows in reference(definitions).items():
        write_csv(out / "reference" / f"{name}.csv", rows)
    returns = out / "returns"
    returns.mkdir(parents=True, exist_ok=True)
    (returns / f"{RETURN}.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_csv(out / "cell_xml_map.csv", mapping)
    return spec


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    spec = build(args.out)
    from rag_core.lineage.reconcile import build as run, reconcile
    db = run(spec, args.out)
    bad = 0
    for cell in spec["cells"]:
        flat = {"cell_id": cell["cell_id"], "expected_value": cell["expected_value"], **cell["queries"]}
        check = reconcile(db, flat)
        l4 = next(lv.amount for lv in check.levels if lv.level == "L4")
        print(f"{cell['cell_ref']:12} L4 {l4:>6g}  expected {cell['expected_value']:>4}  "
              f"{'ok' if check.ok else 'FINDING: ' + ' | '.join(check.findings)}")
        bad += not check.ok
    shared = sum(1 for r in cell_xml_map() if not r["unique"])
    print(f"cell_xml_map.csv: every taxonomy cell; {shared} cells share an XML cell with another (see 'unique').")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
