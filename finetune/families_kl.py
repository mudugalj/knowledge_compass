"""Phase 2 example families from stream C's knowledge layer (rag_core/knowledge, data/mas610_kl).

(f) rules with sources (ontology.yaml through get_definition), including R2 and its FAQ refinement R2a cited as two
    sources; (g) metric explanations (get_cell_value: the SQL is shown, the model explains and never computes);
(h) lineage (get_lineage: which deposits and customers make up a cell); (i) residency traps (nationality is not
residency).

Every figure comes from a tool run. The bank data is [EXAMPLE] only: the pilot set in data/mas610_kl/synthetic plus
generated synthetic variants written to finetune/data/synthetic_kl/ (manifest `synthetic: true`), so the adapter learns
to copy whatever value the evidence holds instead of memorising the pilot's 76. Synthetic use is recorded in the
example metadata (`synthetic: true`), never in the answer text.
"""

from __future__ import annotations

import csv
import random
import re
from functools import lru_cache
from pathlib import Path

from rag_core.knowledge.common import KnowledgeError
from rag_core.knowledge.tools import get_cell_value_tool, get_definition_tool, get_lineage_tool

from . import sources as src
from .families import ex, fillers, keyed

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "data/mas610_kl/synthetic"
VARIANTS = ROOT / "finetune/data/synthetic_kl"
N_VARIANTS = 14
TEST_VARIANTS = {"v13", "v14"}
VALID_VARIANTS = {"v12"}
TYPES = ["NATURAL_PERSON"] * 5 + ["NON_FIN_CORP"] * 2 + ["NBFI", "PSE", "UNINCORPORATED_ENTERPRISE", "NPISH", "OTHERS"]
DEPOSITS = ["DEMAND", "FIXED", "FIXED", "SAVINGS", "SAVINGS", "SAVINGS_CHECKING", "OTHER"]
NATIONS = ["SG", "SG", "MY", "IN", "CN", "GB", "ID", "PH", "AU", "TH"]
PLACES = ["SG", "SG", "SG", "MY", "GB", "HK", "ID", "AU"]


# ---------------------------------------------------------------- synthetic variants [EXAMPLE]

def write_variants(rng: random.Random) -> list[Path]:
    """Generate N_VARIANTS small synthetic banks. Residency follows where the customer lives (R2a)."""
    paths = []
    for v in range(1, N_VARIANTS + 1):
        name = f"v{v:02d}"
        folder = VARIANTS / name
        folder.mkdir(parents=True, exist_ok=True)
        month = rng.choice(["01-31", "02-28", "03-31", "04-30", "05-31", "06-30", "07-31", "08-31", "09-30", "10-31"])
        date = f"2025-{month}"
        usd, eur = round(rng.uniform(1.26, 1.37), 2), round(rng.uniform(1.38, 1.50), 2)
        customers, deposits = [], []
        for i in range(rng.randint(8, 14)):
            cid = f"C{v}{i:02d}"
            kind = rng.choice(TYPES)
            lives = rng.choice(PLACES)
            works = rng.choice(PLACES + [""])
            nation = rng.choice(NATIONS) if kind == "NATURAL_PERSON" else ""
            residency = "RESIDENT" if lives == "SG" else "NON_RESIDENT"
            if kind == "NATURAL_PERSON" and rng.random() < 0.05:
                residency = ""  # missing: the tool must put it on the exception list, never default it
            customers.append({"customer_id": cid, "name": f"[EXAMPLE] customer {cid}", "counterparty_type": kind,
                              "residency": residency, "nationality": nation, "lives_in": lives,
                              "works_in": works if kind == "NATURAL_PERSON" else "", "note": "[EXAMPLE] generated"})
        for j in range(rng.randint(14, 26)):
            owner = rng.choice(customers)
            balance = rng.choice([5, 8, 10, 12, 15, 20, 25, 30, 40, 50, 75, 100, 120, 250, 400, 600]) * 1000
            deposits.append({"deposit_id": f"D{v}{j:02d}", "customer_id": owner["customer_id"], "report_date": date,
                             "deposit_type": rng.choice(DEPOSITS), "currency": rng.choice(["SGD", "SGD", "SGD", "USD", "EUR"]),
                             "balance": balance})
        for file, rows in (("customers.csv", customers), ("deposits.csv", deposits),
                           ("fx_rates.csv", [{"currency": "SGD", "rate_date": date, "rate_to_sgd": "1.0"},
                                             {"currency": "USD", "rate_date": date, "rate_to_sgd": f"{usd:.2f}"},
                                             {"currency": "EUR", "rate_date": date, "rate_to_sgd": f"{eur:.2f}"}])):
            with (folder / file).open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        (folder / "manifest.yaml").write_text(
            "# [EXAMPLE] Generated synthetic bank data for fine-tuning mas610-run3 (finetune/families_kl.py). Not real.\n"
            "synthetic: true\n"
            f"description: Synthetic variant {name} for training the answer model to copy tool output.\n"
            f"report_dates: [\"{date}\"]\n"
            "tables:\n  customers: customers.csv\n  deposits: deposits.csv\n  fx_rates: fx_rates.csv\n")
        paths.append(folder)
    return paths


@lru_cache(maxsize=None)
def mapped_cells() -> tuple[str, ...]:
    tax = src.table("taxonomy")
    rows = tax[(tax.report == "B2_2_I") & (tax.xml_element != "B2_2_I_PSE_WhichSingStatBoards_Amount")
               & tax.dimensions.str.contains("Bk_Deposits")]
    return tuple(sorted(rows["cell"], key=lambda c: (c.rstrip("0123456789"), int(re.sub(r"\D", "", c)))))


def _value_line(text: str) -> tuple[str, str, str]:
    m = re.match(r"Cell (\S+) on (\S+): (\S+) S\$'000", text)
    return m[1], m[2], m[3]


def _filters(text: str) -> str:
    pairs = re.findall(r"AND (?:d|c)\.(\w+) = '([^']+)'", text)
    return ", ".join(f"{k} = {v}" for k, v in pairs)


def _split(variant: str) -> str | None:
    return "test" if variant in TEST_VARIANTS else "valid" if variant in VALID_VARIANTS else "train"


# ---------------------------------------------------------------- (g) metric explanations, (h) lineage

VALUE_Q = ["How is {c} calculated?", "What is the value of {c} on {d}, and how was it computed?",
           "Where does the figure in {c} come from?", "Explain how {c} is worked out for {d}.",
           "Which metric produces {c}, and what does it give?"]
LINEAGE_Q = ["Which deposits make up {c}?", "What contributes to {c} on {d}?", "Trace {c} back to its deposits.",
             "Which customers and deposits are behind the number in {c}?", "Show the lineage of {c} for {d}."]
COMPUTE_Q = ["What is {a} plus {b}?", "Add {a} and {b} for me.", "What is the difference between {a} and {b}?",
             "What is {a} as a share of {b}?"]
CONVERT_Q = ["What is {c} in US dollars?", "Convert {c} to EUR.", "What would {c} be in full dollars instead of thousands?"]


def value_answer(text: str) -> str:
    cell, date, value = _value_line(text)
    metric = re.search(r"- Metric: (\S+) \(status (\w+)", text)
    records = re.search(r"- Contributing records: (\d+)", text)[1]
    flt = _filters(text)
    answer = (f"**{value} S$'000** for {cell} on {date} [[t]]. DuckDB computes it with the registered metric "
              f"**{metric[1]}**: each deposit's balance times its FX rate to SGD, summed and divided by 1000, over "
              f"deposits with {flt} [[t]]. {records} contributing record{'' if records == '1' else 's'} [[t]].")
    exceptions = re.findall(r"- Exception: (.+)", text)
    if exceptions:
        answer += f" The result is incomplete: {'; '.join(exceptions)} [[t]]."
    if metric[2] != "certified":
        answer += f" The metric is {metric[2]}, not certified, so this is not a reported figure [[t]]."
    return answer


def lineage_answer(text: str) -> str:
    head = text.split("\n")[0]
    m = re.match(r"Cell (\S+) on (\S+): (\S+) S\$'000 from (\d+) deposit\(s\); contributions add up to (\S+) \((.+?)\)", head)
    cell, date, value, n, total, match = m.groups()
    items = re.findall(r"^- (D\S+) · (\S+ \S+) held by (\S+) .*?\((\w+), (\w+)\): (\S+)$", text, re.M)
    if n == "0":
        return f"No deposits contribute to {cell} on {date}: the value is {value} S$'000 [[t]]."
    shown = items[:5]
    listed = "; ".join(f"{d} ({amt} {cur}, customer {cust}, {res}): {share}" for d, cur_amt, cust, _, res, share in shown
                       for cur, amt in [cur_amt.split(" ")])
    more = " and the others listed in the lineage" if len(items) > 5 else ""
    tail = "matching the cell value" if match.startswith("matches") else "which does NOT match the cell value"
    answer = (f"**{n} deposit{'' if n == '1' else 's'}** make{'s' if n == '1' else ''} up {cell} on {date} [[t]]: {listed}{more} [[t]]. They add up to {total} "
              f"S$'000, {tail} [[t]].")
    if "names masked" in text:
        answer += " Customer names are masked."
    exceptions = re.findall(r"- Exception: (.+)", text)
    if exceptions:
        answer += f" Not included: {'; '.join(exceptions)} [[t]]."
    return answer


def data_examples(rng: random.Random, folders: list[Path]) -> list[dict]:
    out = []
    cells = mapped_cells()
    for folder in [PILOT] + folders:
        variant = "pilot" if folder == PILOT else folder.name
        split = _split(variant)
        values, nonzero = {}, []
        for c in cells:
            if c in ("D8", "E8"):   # evaluation cells (fund-13, fund-14)
                continue
            try:
                rows = get_cell_value_tool(f"B2_2_I!{c}", data_dir=folder)
            except KnowledgeError:
                continue
            values[c] = rows[0]
            if not re.search(r": 0 S\$'000", rows[0]["text"].split("\n")[0]):
                nonzero.append(c)
        zero = [c for c in values if c not in nonzero]
        picks = nonzero + rng.sample(zero, min(len(zero), max(2, len(nonzero) // 4)))
        rng.shuffle(picks)
        for c in picks[:16]:
            cid = f"B2_2_I!{c}"
            row = values[c]
            date = _value_line(row["text"])[1]
            base = dict(cells=[("B2_2_I", c)], split_key=f"kl:{variant}", force_split=split, synthetic=True,
                        variant=variant)
            qi = rng.randrange(len(VALUE_Q))
            extra = fillers(rng, rng.randint(1, 3))
            if rng.random() < 0.4:
                extra = [dict(get_definition_tool(cid)[0])] + extra[:1]
            out.append(ex("metric", f"metric_value.{qi}", VALUE_Q[qi].format(c=cid, d=date),
                          [keyed(row, "t")] + extra, value_answer(row["text"]), **base))
            lin = get_lineage_tool(cid, data_dir=folder)[0]
            qi = rng.randrange(len(LINEAGE_Q))
            extra = [dict(row)] if rng.random() < 0.4 else []
            out.append(ex("lineage", f"lineage.{qi}", LINEAGE_Q[qi].format(c=cid, d=date),
                          [keyed(lin, "t")] + extra + fillers(rng, rng.randint(1, 2)), lineage_answer(lin["text"]), **base))
        # the model never computes: a sum, difference, share or conversion the evidence does not hold
        for _ in range(4 if variant != "pilot" else 2):
            if len(nonzero) < 2:
                break
            a, b = rng.sample(nonzero, 2)
            ra, rb = dict(values[a], _key="a"), dict(values[b], _key="b")
            va, vb = _value_line(ra["text"])[2], _value_line(rb["text"])[2]
            qi = rng.randrange(len(COMPUTE_Q))
            out.append(ex("metric", f"no_compute.{qi}", COMPUTE_Q[qi].format(a=f"B2_2_I!{a}", b=f"B2_2_I!{b}"),
                          [ra, rb] + fillers(rng, 1),
                          f"The evidence gives B2_2_I!{a} = {va} S$'000 [[a]] and B2_2_I!{b} = {vb} S$'000 [[b]], but no "
                          f"combined figure. I do not calculate figures myself: the database does, through a registered "
                          f"metric, so ask for that figure to be computed and it can be cited.",
                          cells=[("B2_2_I", a), ("B2_2_I", b)], split_key=f"kl:{variant}", force_split=split,
                          synthetic=True, variant=variant))
        for c in rng.sample(nonzero, min(2, len(nonzero))):
            row = dict(values[c], _key="t")
            qi = rng.randrange(len(CONVERT_Q))
            out.append(ex("metric", f"no_convert.{qi}", CONVERT_Q[qi].format(c=f"B2_2_I!{c}"), [row] + fillers(rng, 2),
                          f"The evidence gives B2_2_I!{c} only in S$'000: {_value_line(row['text'])[2]} [[t]]. It does not "
                          f"contain the converted figure, and I do not compute it; a registered metric would have to "
                          f"produce it.", cells=[("B2_2_I", c)], split_key=f"kl:{variant}", force_split=split,
                          synthetic=True, variant=variant))
    return out


# ---------------------------------------------------------------- (f) rules with sources

RULES_Q = ["Which rules govern {c}?", "What definitions and rules apply to {c}?", "Which MAS rules support the figure in {c}?",
           "List the rules behind {c}, with their sources."]


def _faq(location_part: str) -> dict:
    return next(r for r in src.doc_chunks("faq") if location_part in r["text"][:80])


def _guideline(number: int) -> dict:
    return next(r for r in src.doc_chunks("guidelines") if r["text"].startswith(f"### Guideline {number}. "))


def rule_examples(rng: random.Random) -> list[dict]:
    out = []
    cells = [c for c in mapped_cells() if c not in ("D8", "E8")]
    faq_q16, faq_q1, guide50 = _faq("Annex-1 · Q16 "), _faq("Annex-1 · Q1 "), _guideline(50)
    for c in rng.sample(cells, 70):
        cid = f"B2_2_I!{c}"
        d = get_definition_tool(cid)[0]
        text = d["text"]
        rules = re.findall(r"^- (R\d+a?) (.+?): ", text, re.M)
        if not rules:
            continue
        split_key = f"rule:{c}"
        listed = "; ".join(f"**{rid}** {title}" for rid, title in rules)
        q = rng.choice(RULES_Q).format(c=cid)
        answer = f"{listed} [[t]]."
        if any(rid == "R2a" for rid, _ in rules):
            answer += " R2a, from the FAQ of 3 Dec 2024, refines R2, so both apply and both are cited [[t]]."
        todo = [rid for rid, _ in rules if re.search(rf"^- {rid} .*\n(?:  - Source: .*\n)*?  - Source: .*\[TODO\]", text, re.M)]
        if todo:
            answer += (f" Some sources of {', '.join(todo)} (the Notice appendices) are not in our document set yet, so "
                       f"those paraphrases are still to be verified [[t]].")
        out.append(ex("rules", "rules_for_cell", q, [keyed(d, "t")] + fillers(rng, rng.randint(1, 3)), answer,
                      cells=[("B2_2_I", c)], split_key=split_key))
        # residency of natural persons: R2 (Guidelines) and R2a (FAQ), two sources
        if any(rid == "R2a" for rid, _ in rules) and rng.random() < 0.6:
            faq = rng.choice([faq_q16, faq_q1])
            rows = [keyed(d, "d"), keyed(faq, "f"), keyed(guide50, "g")]
            rng.shuffle(rows)
            q = rng.choice([f"How is the residency of a natural person decided for {cid}?",
                            f"For {cid}, which residency rule applies and where does it come from?",
                            f"Is a customer in {cid} resident because of where they work?"])
            out.append(ex("rules", "residency_two_sources", q, rows + fillers(rng, 1),
                          "By where the person lives (or intends to live), not by the place of work or source of income "
                          "[[f]]. This FAQ clarification of 3 Dec 2024 is rule R2a, which refines R2 [[d]]; under R2 the "
                          "Guidelines put the country or jurisdiction where the person lives first, then place of work, "
                          "then main source of income [[g]]. Both sources apply, and the later FAQ is the more specific.",
                          cells=[("B2_2_I", c)], split_key=split_key))
    # R5: head office balances are demand deposits
    faq_r5 = _faq("Annex-2 Part I · Q1 ")
    for q in ["Where do fixed deposits from our head office go in B2_2_I?",
              "Are balances with the head office's overseas branches reported by deposit type?",
              "A fixed deposit is held for our head office. Which row of B2 Annex 2 Part I does it use?",
              "How should balances with the bank's head office be classified on the deposits form?"]:
        for _ in range(3):
            rows = [keyed(faq_r5, "t")] + fillers(rng, rng.randint(2, 3), exclude=[faq_r5])
            rng.shuffle(rows)
            out.append(ex("rules", "head_office_demand", q, rows,
                          "Under **demand deposits**, whatever their type (demand, fixed etc.): MAS confirms that all "
                          "deposits and balances with the bank's head office and other branches of head office are "
                          "reported under demand deposits [[t]].", split_key=f"rule:R5:{q}"))
    return out


# ---------------------------------------------------------------- (i) residency traps

SCENARIOS = [  # (who, lives, works, resident?)
    ("an Indian citizen", "in Singapore", "in Singapore", True), ("a Malaysian citizen", "in Johor", "in Singapore", False),
    ("a Singapore citizen", "in London", "in London", False), ("a Singapore citizen", "in Sydney", "for a Singapore firm remotely", False),
    ("a Chinese national", "in Singapore", "in Shenzhen", True), ("a British expatriate", "in Singapore", "in Singapore", True),
    ("a Singapore permanent resident", "in Kuala Lumpur", "in Singapore", False),
    ("an Indonesian citizen", "in Batam", "in Singapore", False), ("a Thai citizen", "in Singapore", "in Bangkok", True),
    ("a Singaporean", "in Singapore", "in Hong Kong", True), ("an Australian citizen", "in Perth", "in Singapore", False),
    ("a Filipino citizen", "in Singapore", "in Singapore", True),
]
TRAP_Q = ["Customer X is {who} who lives {lives} and works {works}. Is X's fixed deposit reported as resident in B2_2_I?",
          "{Who} lives {lives} and works {works}. Resident or non-resident for MAS 610?",
          "Should a deposit of {who} living {lives} (working {works}) go in the residents table?",
          "We classify residency by nationality. For {who} living {lives}, is that right?"]


def trap_examples(rng: random.Random) -> list[dict]:
    out = []
    faq_q16, faq_q1, guide50 = _faq("Annex-1 · Q16 "), _faq("Annex-1 · Q1 "), _guideline(50)
    k9 = src.cell_lookup("B2_2_I", "K9")
    for who, lives, works, resident in SCENARIOS:
        for qi in rng.sample(range(len(TRAP_Q)), 3):
            faq = rng.choice([faq_q16, faq_q1])
            rows = [keyed(faq, "f"), keyed(guide50, "g")]
            nationality_q = qi == 3
            if nationality_q:
                rows.append(keyed(k9, "k"))
            rng.shuffle(rows)
            q = TRAP_Q[qi].format(who=who, Who=who[0].upper() + who[1:], lives=lives, works=works)
            verdict = "**Resident in Singapore.**" if resident else "**Non-resident.**"
            answer = (f"{verdict} Residency is decided by where the person lives (or intends to live), not by the place "
                      f"of work or source of income [[f]]. Citizenship does not decide it: in the Guidelines' examples a "
                      f"Singaporean PR living in Malaysia and working in Singapore is resident in Malaysia, and a Thai "
                      f"citizen living in Singapore is resident in Singapore [[g]].")
            if nationality_q:
                answer = ("**No.** Residency is not nationality: it is decided by where the person lives (or intends to "
                          "live), not by the place of work or source of income [[f]], and the Guidelines' examples give "
                          "residency by where the person lives whatever their citizenship [[g]]. Nationality matters only "
                          f"where the form asks for it, such as the column {k9_column(k9)} [[k]]. "
                          + ("This customer, living " + lives + ", is " + ("resident." if resident else "non-resident.")))
            out.append(ex("residency_trap", f"trap.{qi}", q, rows + fillers(rng, rng.randint(1, 2), exclude=rows),
                          answer, split_key=f"trap:{who}:{lives}"))
    # lineage view of the trap: a non-citizen counted as resident, from tool output
    for folder in [PILOT] + sorted(VARIANTS.glob("v*")):
        variant = "pilot" if folder == PILOT else folder.name
        customers = {r["customer_id"]: r for r in csv.DictReader((folder / "customers.csv").open())}
        for c in ("J9", "J10", "J20", "H30", "H31"):
            try:
                lin = get_lineage_tool(f"B2_2_I!{c}", data_dir=folder)[0]
            except KnowledgeError:
                continue
            for dep, cust, res in re.findall(r"^- (D\S+) · \S+ \S+ held by (\S+) .*?\(NATURAL_PERSON, (\w+)\)", lin["text"], re.M):
                nat = customers.get(cust, {}).get("nationality", "")
                foreign = nat and nat != "SG"
                if not ((foreign and res == "RESIDENT") or (nat == "SG" and res == "NON_RESIDENT")):
                    continue
                desc = "is not a Singapore citizen" if foreign else "is a Singapore citizen"
                rows = [keyed(lin, "l"), keyed(rng.choice([faq_q16, faq_q1]), "f")]
                q = f"Customer {cust} {desc}. Why is deposit {dep} counted in B2_2_I!{c}?"
                answer = (f"Because the table follows residency, not citizenship. The lineage records {cust} as {res} "
                          f"[[l]], and residency is decided by where the person lives (or intends to live), not by the "
                          f"place of work or source of income [[f]]. Citizenship would matter only for an "
                          f"\"of which Singapore Citizens\" column.")
                out.append(ex("residency_trap", "trap_lineage", q, rows + fillers(rng, 1), answer,
                              cells=[("B2_2_I", c)], split_key=f"kl:{variant}", force_split=_split(variant),
                              synthetic=True, variant=variant))
    return out


def k9_column(k9: dict) -> str:
    m = re.search(r"Column header: (.+)", k9["text"])
    return f"“{m[1]}” (cell K9)"


def examples(rng: random.Random) -> list[dict]:
    folders = write_variants(random.Random(6102))
    return data_examples(rng, folders) + rule_examples(rng) + trap_examples(rng)
