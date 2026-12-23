"""Generate the Acme (fictional Harbourlight Instruments) quarterly revenue case.

A deliberately connected case: numbers live in multi-tab Excel, reasons in Markdown, decisions and policy in
PDF, and "results" files restate computed figures in Markdown, Excel and PDF. One question usually needs
several of them. Every figure is computed once here and reused by the documents and by the expected answers
in data/questions/acme.json, so they cannot disagree.

    python data/acme/generate.py        # rewrites data/acme/* and data/questions/acme.json
"""

import json
import textwrap
from pathlib import Path

import numpy as np
import pandas as pd
import pymupdf

ROOT = Path(__file__).parent
QUESTIONS = ROOT.parent / "questions" / "acme.json"
QUARTERS = ["2024Q1", "2024Q2", "2024Q3", "2024Q4", "2025Q1", "2025Q2"]
REGIONS = ["APAC", "EMEA", "Americas"]
PRODUCTS = ["Sensors", "Controllers", "Services"]
BASE = {"APAC": (900, 600, 300), "EMEA": (800, 500, 400), "Americas": (1000, 700, 500)}  # 2024Q1, USD thousand
UNIT_PRICE = {"Sensors": 0.5, "Controllers": 2.0, "Services": 5.0}  # USD thousand per unit
DRIFT = {"APAC": 1.02, "EMEA": 1.03, "Americas": 1.015}  # smooth growth per quarter
EVENTS = {  # (quarter, region, product): multiplier on the smooth trend
    ("2024Q3", "APAC", "Sensors"): 0.78, ("2024Q3", "APAC", "Controllers"): 0.78,
    ("2024Q4", "APAC", "Sensors"): 0.90, ("2024Q4", "APAC", "Controllers"): 0.90,
    ("2025Q1", "EMEA", "Controllers"): 1.35, ("2025Q2", "EMEA", "Controllers"): 1.35,
    ("2025Q2", "Americas", "Services"): 0.82,
}
TARGET_UPLIFT = 0.97  # the plan sits 3% below the smooth trend, so only a disruption misses it


def revenue_table() -> pd.DataFrame:
    rows = []
    for q, quarter in enumerate(QUARTERS):
        for region in REGIONS:
            for p, product in enumerate(PRODUCTS):
                revenue = round(BASE[region][p] * DRIFT[region] ** q * EVENTS.get((quarter, region, product), 1.0))
                rows.append({"quarter": quarter, "year": quarter[:4], "region": region, "product": product,
                             "units": round(revenue / UNIT_PRICE[product]), "revenue_usd_k": revenue})
    return pd.DataFrame(rows)


def targets_table() -> pd.DataFrame:
    rows = [{"quarter": quarter, "region": region,
             "target_usd_k": round(sum(BASE[region]) * DRIFT[region] ** q * TARGET_UPLIFT)}
            for q, quarter in enumerate(QUARTERS) for region in REGIONS]
    return pd.DataFrame(rows)


def costs_table() -> pd.DataFrame:
    rows = [{"quarter": quarter, "category": category, "cost_usd_k": round(base * 1.02 ** q)}
            for q, quarter in enumerate(QUARTERS)
            for category, base in (("Cost of goods", 2100), ("Logistics", 380), ("Sales and marketing", 450))]
    return pd.DataFrame(rows)


ORDERS_PER_CELL = 2800  # 54 region-product-quarter cells -> about 150,000 orders: too many to narrate, so SQL
CHANNELS = {"Direct": 0.5, "Distributor": 0.3, "Online": 0.2}


def orders_table(revenue: pd.DataFrame) -> pd.DataFrame:
    """Transactions that add up, to the dollar, to each cell of the revenue workbook."""
    rng = np.random.default_rng(7)
    frames = []
    for cell in revenue.itertuples():
        total = int(cell.revenue_usd_k) * 1000
        weights = rng.dirichlet(np.full(ORDERS_PER_CELL, 4.0))
        values = np.floor(weights * total).astype(int)
        values[: total - values.sum()] += 1  # hand out the rounding remainder so the sum is exact
        month = rng.integers(0, 3, ORDERS_PER_CELL) + 3 * (int(cell.quarter[-1]) - 1) + 1
        frames.append(pd.DataFrame({
            "order_date": pd.to_datetime({"year": int(cell.year), "month": month, "day": rng.integers(1, 28, ORDERS_PER_CELL)}),
            "quarter": cell.quarter, "region": cell.region, "product": cell.product,
            "channel": rng.choice(list(CHANNELS), ORDERS_PER_CELL, p=list(CHANNELS.values())),
            "order_value_usd": values}))
    orders = pd.concat(frames, ignore_index=True).sort_values("order_date", kind="stable").reset_index(drop=True)
    orders.insert(0, "order_id", [f"ORD-{n:06d}" for n in range(1, len(orders) + 1)])
    return orders


GLOSSARY = """# Orders: column meanings

- order_id: unique order number.
- order_date: the day the customer order was booked.
- quarter: fiscal quarter of the order, written like 2024Q3. Fiscal quarters equal calendar quarters.
- region: sales region: APAC (Asia Pacific), EMEA (Europe, Middle East, Africa) or Americas.
- product: product line: Sensors, Controllers or Services.
- channel: how the customer bought: Direct, Distributor or Online.
- order_value_usd: order value in whole US dollars (not thousands). Revenue in the finance workbooks is in USD thousand,
  so revenue_usd_k x 1000 equals the sum of order_value_usd for the same quarter, region and product.
"""


def results_tables(revenue: pd.DataFrame, targets: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """The 'excel results': quarter-on-quarter and versus-target figures computed from the detail."""
    by_region = revenue.groupby(["quarter", "region"], as_index=False)["revenue_usd_k"].sum()
    by_region["previous_quarter_usd_k"] = by_region.groupby("region")["revenue_usd_k"].shift()
    by_region["qoq_pct"] = ((by_region.revenue_usd_k / by_region.previous_quarter_usd_k - 1) * 100).round(1)
    by_region = by_region.merge(targets, on=["quarter", "region"])
    by_region["vs_target_pct"] = ((by_region.revenue_usd_k / by_region.target_usd_k - 1) * 100).round(1)
    total = by_region.groupby("quarter", as_index=False)[["revenue_usd_k", "target_usd_k"]].sum()
    total["qoq_pct"] = (total.revenue_usd_k.pct_change() * 100).round(1)
    total["vs_target_pct"] = ((total.revenue_usd_k / total.target_usd_k - 1) * 100).round(1)
    detail = revenue.pivot_table(index=["region", "product"], columns="quarter", values="revenue_usd_k").reset_index()
    return {"QoQ_by_region": by_region, "Total": total, "Product_detail": detail}


def order_facts(orders: pd.DataFrame) -> dict:
    cell = orders[(orders.region == "EMEA") & (orders["product"] == "Controllers") & (orders.quarter == "2025Q1")]
    by_channel = orders[orders.quarter == "2025Q2"].groupby("channel").order_value_usd.sum()
    americas_services = orders[(orders.region == "Americas") & (orders["product"] == "Services")]
    return {
        "orders_total": len(orders),
        "apac_q3_orders": int(((orders.region == "APAC") & (orders.quarter == "2024Q3")).sum()),
        "emea_controllers_q1_25_value": int(cell.order_value_usd.sum()),
        "top_channel_q2_25": by_channel.idxmax(), "top_channel_q2_25_value": int(by_channel.max()),
        "americas_services_avg_order": round(float(americas_services.order_value_usd.mean()), 2),
    }


def facts(revenue: pd.DataFrame, results: dict[str, pd.DataFrame]) -> dict:
    """Every number that appears in prose or in an expected answer."""
    region, total = results["QoQ_by_region"], results["Total"]
    row = lambda q, r: region[(region.quarter == q) & (region.region == r)].iloc[0]  # noqa: E731
    last = total[total.quarter == "2025Q2"].iloc[0]
    q2 = region[region.quarter == "2025Q2"]
    emea_products = revenue[(revenue.region == "EMEA") & (revenue.quarter.isin(["2024Q4", "2025Q1"]))] \
        .pivot_table(index="product", columns="quarter", values="revenue_usd_k")
    controllers_growth = round((emea_products.loc["Controllers", "2025Q1"] / emea_products.loc["Controllers", "2024Q4"] - 1) * 100, 1)
    return {
        "apac_q3_qoq": row("2024Q3", "APAC").qoq_pct, "apac_q3_rev": int(row("2024Q3", "APAC").revenue_usd_k),
        "apac_q2_rev": int(row("2024Q3", "APAC").previous_quarter_usd_k),
        "apac_2024": int(revenue[(revenue.region == "APAC") & (revenue.year == "2024")].revenue_usd_k.sum()),
        "total_q2_25": int(last.revenue_usd_k), "total_q2_25_target": int(last.target_usd_k),
        "total_q2_25_qoq": last.qoq_pct, "total_q2_25_vs_target": last.vs_target_pct,
        "americas_q2_25": int(q2[q2.region == "Americas"].revenue_usd_k.iloc[0]),
        "americas_q2_25_target": int(q2[q2.region == "Americas"].target_usd_k.iloc[0]),
        "americas_q2_25_vs_target": q2[q2.region == "Americas"].vs_target_pct.iloc[0],
        "fastest_region_q2_25": q2.loc[q2.qoq_pct.idxmax(), "region"],
        "missed_regions_q2_25": q2[q2.vs_target_pct < 0].region.tolist(),
        "emea_controllers_growth_q1_25": controllers_growth,
    }


def check_story(results: dict[str, pd.DataFrame]) -> None:
    """The prose claims things about the numbers. Fail loudly if the data stops supporting them."""
    region = results["QoQ_by_region"]
    missed = {(r.quarter, r.region) for r in region.itertuples() if r.vs_target_pct < 0}
    assert missed == {("2024Q3", "APAC"), ("2024Q4", "APAC"), ("2025Q2", "Americas")}, missed
    first = region[region.quarter == "2025Q1"]
    assert first.loc[first.qoq_pct.idxmax(), "region"] == "EMEA"
    last = region[region.quarter == "2025Q2"]
    assert last.loc[last.qoq_pct.idxmax(), "region"] == "EMEA"
    assert last[last.region == "Americas"].qoq_pct.iloc[0] < 0


def money(value: float) -> str:
    return f"USD {value:,.0f}k"


def commentary_md(f: dict) -> str:
    return f"""---
title: Quarterly commentary
data_files: [revenue_by_quarter.xlsx, results_qoq.xlsx]
---
# Harbourlight Instruments · quarterly commentary

Figures are USD thousand. Detail: [revenue by quarter](../finance/revenue_by_quarter.xlsx).
Computed growth and target comparisons: [quarter-on-quarter results](../finance/results_qoq.xlsx).

## 2024Q3

APAC revenue fell {abs(f['apac_q3_qoq'])}% quarter on quarter, from {money(f['apac_q2_rev'])} to {money(f['apac_q3_rev'])}.
The cause was the Singapore port strike of 14 to 29 September 2024, which held back Sensors and Controllers
shipments. Services were not affected. Management started Operation Anchor in 2024Q4: a second freight route
through Port Klang and a safety stock of 6 weeks for APAC.

## 2024Q4

APAC recovered part of the loss as Operation Anchor routed shipments through Port Klang. Full recovery was
reached in 2025Q1.

## 2025Q1

EMEA Controllers grew {f['emea_controllers_growth_q1_25']}% quarter on quarter after the launch of the Atlas-2
controller in January 2025. EMEA was the fastest growing region in the quarter.

## 2025Q2

A large Americas Services contract slipped to 2025Q3 because the customer postponed its site acceptance.
Americas Services revenue therefore fell and Americas missed its target. Other regions grew in line with plan.
"""


def summary_md(f: dict) -> str:
    return f"""# 2025Q2 results summary

- Total revenue was {money(f['total_q2_25'])} against a target of {money(f['total_q2_25_target'])}
  ({f['total_q2_25_vs_target']:+.1f}% versus target).
- Quarter-on-quarter growth was {f['total_q2_25_qoq']:+.1f}%.
- Americas revenue was {money(f['americas_q2_25'])} against a target of {money(f['americas_q2_25_target'])}
  ({f['americas_q2_25_vs_target']:+.1f}%). Americas is the only region below target.
- The fastest growing region was {f['fastest_region_q2_25']}.

Source figures: [results workbook](../finance/results_qoq.xlsx).
Explanations: [quarterly commentary](quarterly_commentary.md).
"""


def board_pages(f: dict) -> list[str]:
    return [
        f"""Harbourlight Instruments Board Report 2025Q2

1. Headline results
Revenue for 2025Q2 was {money(f['total_q2_25'])}, {f['total_q2_25_qoq']:+.1f}% on the previous quarter and
{f['total_q2_25_vs_target']:+.1f}% against the plan of {money(f['total_q2_25_target'])}.
Americas was the only region below target at {money(f['americas_q2_25'])} versus {money(f['americas_q2_25_target'])}.""",
        """2. Regional position
APAC has fully recovered from the 2024Q3 port strike. Operation Anchor, started in 2024Q4, remains in place:
dual freight routes through Singapore and Port Klang and a 6 week safety stock.
EMEA continues to benefit from the Atlas-2 controller launched in January 2025.
Americas: a Services contract worth about USD 180k per quarter slipped to 2025Q3 after the customer postponed
site acceptance.""",
        """3. Decisions requested
The board is asked to approve (a) continued funding of Operation Anchor through 2025Q4,
(b) a second Atlas-2 production line in EMEA, and (c) a weekly review of the delayed Americas Services contract
until acceptance is signed.""",
    ]


def policy_pages() -> list[str]:
    return ["""Revenue Recognition Policy

Sensors and Controllers: revenue is recognised at a point in time, when control passes to the customer on delivery.
Services: revenue is recognised over time, evenly across the service period.
Multi-element contracts: the price is allocated to each element in proportion to its standalone selling price.
Foreign currency: results are translated at the average rate for the quarter and reported in USD thousand."""]


def write_pdf(path: Path, pages: list[str]) -> None:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        body = "\n".join("\n".join(textwrap.wrap(line, 90)) or " " for line in text.splitlines())
        page.insert_textbox(pymupdf.Rect(50, 60, 545, 790), body, fontsize=11, fontname="helv")
    document.save(path)


def write_workbook(path: Path, sheets: dict[str, pd.DataFrame]) -> None:
    with pd.ExcelWriter(path) as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)


def expected_questions(f: dict, o: dict) -> dict:
    def q(number, query, tags, sources=None, facts=None, negative=False):
        expected = {"sources": sources or [], "facts": facts or []}
        if negative:
            expected = {"negative": True}
        return {"id": f"acme-{number:02d}", "query": query, "tags": tags, "expected_output": expected}
    workbook = {"any_of": ["revenue_by_quarter.xlsx", "results_qoq.xlsx"]}
    orders = {"document": "transactions.parquet"}
    commentary, board, policy = ({"document": n} for n in ("quarterly_commentary.md", "board_report_2025Q2.pdf",
                                                           "revenue_recognition_policy.pdf"))
    items = [
        q(1, "Why did APAC revenue fall in 2024Q3 and by how much quarter on quarter?", ["multi-source"],
          [workbook, commentary], [f"{abs(f['apac_q3_qoq'])}%", "port strike"]),
        q(2, "Which region missed its target in 2025Q2 and why?", ["multi-source"],
          [workbook, commentary], ["Americas", "contract"]),
        q(3, "What was total revenue in 2025Q2 and how did it compare with the target?", ["multi-source"],
          [workbook, board], [f"{f['total_q2_25']:,}", f"{f['total_q2_25_target']:,}"]),
        q(4, "How is Services revenue recognised?", ["pdf"], [policy], ["over time"]),
        q(5, "Which product drove EMEA growth in 2025Q1 and what was behind it?", ["multi-source"],
          [workbook, commentary], ["Controllers", "Atlas-2"]),
        q(6, "What is the total APAC revenue for 2024?", ["calculation"], [workbook], [f"{f['apac_2024']:,}"]),
        q(7, "What is the name of the APAC supply recovery programme and when did it start?", ["multi-source"],
          [commentary, board], ["Operation Anchor", "2024Q4"]),
        q(8, "Compare Americas revenue with its target in 2025Q2.", ["table"], [workbook],
          [f"{f['americas_q2_25']:,}", f"{f['americas_q2_25_target']:,}"]),
        q(9, "Summarise 2025Q2: total revenue, versus target, and the fastest growing region.", ["multi-source"],
          [workbook, board], [f"{f['total_q2_25']:,}", f['fastest_region_q2_25']]),
        q(10, "What decisions is the board asked to make?", ["pdf"], [board], ["Operation Anchor", "Atlas-2"]),
        q(13, "How many orders were placed in APAC in 2024Q3?", ["sql"], [orders], [f"{o['apac_q3_orders']:,}"]),
        q(14, "What was the total order value of EMEA Controllers orders in 2025Q1?", ["sql"], [orders],
          [f"{o['emea_controllers_q1_25_value']:,}"]),
        q(15, "Which sales channel had the highest total order value in 2025Q2?", ["sql"], [orders],
          [o["top_channel_q2_25"]]),
        q(16, "What is the average order value of Americas Services orders?", ["sql"], [orders],
          [f"{o['americas_services_avg_order']:,.2f}"]),
        q(17, "How many orders are in the order file in total, and what did EMEA Controllers orders add up to in 2025Q1?",
          ["sql"], [orders], [f"{o['orders_total']:,}", f"{o['emea_controllers_q1_25_value']:,}"]),
        q(11, "What was revenue in Latin America in 2023?", ["negative"], negative=True),
        q(12, "What is the CEO's salary?", ["negative"], negative=True),
    ]
    return {"dataset_id": "acme-revenue-v1", "synthetic": True, "queries": items}


def main() -> None:
    revenue, targets = revenue_table(), targets_table()
    results = results_tables(revenue, targets)
    check_story(results)
    f = facts(revenue, results)
    (ROOT / "finance").mkdir(exist_ok=True)
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "policy").mkdir(exist_ok=True)
    write_workbook(ROOT / "finance" / "revenue_by_quarter.xlsx",
                   {"Revenue": revenue, "Targets": targets, "Costs": costs_table()})
    write_workbook(ROOT / "finance" / "results_qoq.xlsx", results)
    orders = orders_table(revenue)
    orders.to_parquet(ROOT / "finance" / "transactions.parquet", index=False)
    (ROOT / "finance" / "transactions.glossary.md").write_text(GLOSSARY, encoding="utf-8")
    (ROOT / "reports" / "quarterly_commentary.md").write_text(commentary_md(f), encoding="utf-8")
    (ROOT / "reports" / "results_summary.md").write_text(summary_md(f), encoding="utf-8")
    write_pdf(ROOT / "reports" / "board_report_2025Q2.pdf", board_pages(f))
    write_pdf(ROOT / "policy" / "revenue_recognition_policy.pdf", policy_pages())
    QUESTIONS.write_text(json.dumps(expected_questions(f, order_facts(orders)), indent=1) + "\n", encoding="utf-8")
    print(json.dumps({**f, **order_facts(orders)}, indent=1, default=str))


if __name__ == "__main__":
    main()
