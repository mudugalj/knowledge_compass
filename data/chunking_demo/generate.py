"""Generate the chunking demo: a fictional bank's production incidents and change requests.

Meant for trying chunking strategies on every allowed input format:

    incidents.xlsx                    80,000 manually typed incident tickets (+ an applications tab)
    change_requests.csv               30,000 change requests, some linked to incidents
    service_levels.parquet            daily availability per application (numbers only, so SQL)
    incident_management_policy.pdf    severity levels, SLAs, escalation, post-incident review
    ops_review_2025Q2.pptx            the quarterly operations review slides

Free text is typed by people, so it is lowercase, abbreviated and sometimes misspelt on purpose.
Everything is seeded: the same command writes the same files and the same questions.

    python data/chunking_demo/generate.py           # needs python-pptx for the slides
    python data/chunking_demo/generate.py --rows 5000   # a small trial
"""

import argparse
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pymupdf

ROOT = Path(__file__).parent
QUESTIONS = ROOT.parent / "questions" / "chunking_demo.json"
START, END = datetime(2024, 1, 1), datetime(2025, 6, 30)

APPS = {  # name: (owner team, tier)
    "Internet Banking": ("Digital Channels", 1), "Mobile Banking": ("Digital Channels", 1),
    "Payments Hub": ("Payments", 1), "Card Management": ("Cards", 1), "Core Banking": ("Core Platform", 1),
    "ATM Switch": ("Cards", 1), "Loan Origination": ("Lending", 2), "Treasury Front Office": ("Markets", 2),
    "Customer Data Hub": ("Data Platform", 2), "Regulatory Reporting": ("Finance Tech", 2),
    "General Ledger": ("Finance Tech", 2), "Fraud Monitoring": ("Risk Tech", 1),
    "Contact Centre CRM": ("Service Tech", 3), "HR Portal": ("Corporate IT", 3),
}
APP_NAMES = list(APPS)
PEOPLE = ["Anita Rao", "Wei Lim", "Priya Nair", "Daniel Tan", "Sofia Marino", "Kenji Sato", "Fatima Khan", "Liam Murphy",
          "Mei Chen", "Arjun Mehta", "Hannah Brooks", "Omar Haddad", "Grace Lee", "Rahul Verma", "Elena Petrova",
          "Marcus Wong", "Isha Kapoor", "Tom Becker", "Nur Aisyah", "Carlos Diaz"]
ENGINEERS = ["Ravi Shankar", "Li Na", "Jonas Berg", "Deepa Iyer", "Ahmed Saleh", "Chloe Martin", "Vikram Joshi",
             "Yuki Tanaka", "Paul Okafor", "Samira Ali", "Ben Cooper", "Ming Zhao"]
CHANNELS = ["Service desk call", "Email", "Monitoring alert", "Business user chat", "Branch escalation"]
SEVERITY = {"P1": (4, 0.04), "P2": (8, 0.16), "P3": (72, 0.45), "P4": (240, 0.35)}  # SLA hours, share

CAUSES = {  # key: (category, cause text variants, resolution variants, symptom variants)
    "db_conn": ("Database",
                ["db connection pool exhausted", "connection pool maxed out after batch job", "too many open db sessions, pool not releasing"],
                ["restarted app pool and raised max connections from 200 to 400", "killed idle sessions and bounced the app server",
                 "increased pool size, DBA cleared blocking sessions"],
                ["users getting timeout on login", "pages not loading, spinning forever", "txns failing with db timeout error"]),
    "memory": ("Application",
               ["memory leak in session cache", "heap exhausted after release, gc thrashing", "jvm out of memory on node 2"],
               ["rolling restart of app nodes, heap increased to 8gb", "restarted jvm, hotfix to evict stale sessions deployed",
                "failed over to node 1 and restarted node 2"],
               ["app very slow, then crashed", "intermittent 503 for customers", "nodes going down one by one"]),
    "cert": ("Security",
             ["expired ssl certificate on load balancer", "tls cert not renewed in time", "client certificate expired for partner link"],
             ["installed renewed certificate and restarted web tier", "emergency cert renewal done by infra team, added to expiry calendar",
              "imported new cert chain, partner re-tested ok"],
             ["customers see browser security warning", "api calls rejected, handshake failure", "partner says cannot connect"]),
    "network": ("Network",
                ["firewall rule change blocked port 8443", "wan link flapping between dc1 and dc2", "dns resolution failing for internal service"],
                ["rolled back firewall rule", "isp fixed the link, traffic moved back after 2 hrs", "corrected dns record, flushed cache on app servers"],
                ["unable to reach service from branch", "random packet loss, calls dropping", "service unreachable from some sites only"]),
    "deploy": ("Change",
               ["defect introduced in last release", "config mismatch between uat and prod after deployment", "missing db migration script in release"],
               ["rolled back to previous version", "config corrected and service restarted", "ran missing migration manually, release re-validated"],
               ["errors started right after deployment", "feature not working since last night's release", "wrong values showing on screen"]),
    "batch": ("Batch",
              ["eod batch job overran into business hours", "upstream file not received so batch waited", "batch job failed on bad record"],
              ["restarted job from checkpoint after removing bad record", "got file resent by upstream team, batch resumed", "killed job, reran with reduced volume"],
              ["balances not updated in morning", "reports empty at start of day", "statements generated late"]),
    "capacity": ("Infrastructure",
                 ["disk full on log partition", "cpu saturated due to month end volume", "storage latency on san after backup window"],
                 ["purged old logs and added log rotation", "scaled out 2 extra nodes for month end", "moved backup window, san vendor tuned cache"],
                 ["server not responding", "very slow response at peak hours", "app errors writing files"]),
    "vendor": ("Third party",
               ["card network outage at scheme side", "payment gateway vendor degraded", "sms provider delay in otp delivery"],
               ["vendor restored service, we reprocessed pending txns", "switched traffic to secondary provider", "vendor fix confirmed, monitored for 24 hrs"],
               ["card txns declining", "payments stuck in pending", "customers not receiving otp"]),
    "access": ("Access",
               ["service account locked after password policy run", "role mapping missing for new user group", "sso token expiry misconfigured"],
               ["unlocked account and exempted from rotation, owner informed", "added role mapping, users re-login", "set token expiry to 8h, idp team confirmed"],
               ["users cannot login", "access denied for the whole team", "keeps asking to login again"]),
    "data": ("Data quality",
             ["duplicate customer records after migration", "wrong fx rate loaded from feed", "null values in mandatory field from source"],
             ["merged duplicates with data fix script, dq rule added", "reloaded correct rates and reran valuations", "source team corrected extract, reloaded"],
             ["customer sees two profiles", "pnl numbers look wrong", "report shows blanks"]),
}
TYPOS = {"the": "teh", "service": "servic", "customer": "custmer", "because": "becuase", "restart": "restrat",
         "database": "databse", "issue": "isue", "failed": "faild", "users": "usrs", "morning": "mornig"}
FILLER = ["pls check", "urgent", "fyi", "as discussed on call", "", "", "", "see attached screenshot", "per mgr request",
          "same as last time", "", "no workaround", "customers impacted"]
CR_TYPES = {"Standard": 0.45, "Normal": 0.4, "Emergency": 0.08, "Major": 0.07}
CR_REASONS = ["upgrade {a} to latest version", "apply security patch on {a} servers", "add new field to {a} screen as per business ask",
              "renew certificates for {a}", "increase capacity for {a} before month end", "migrate {a} database to new cluster",
              "fix defect found in {a} uat", "decommission old batch job in {a}", "enable new payment type in {a}",
              "change firewall rule for {a} integration", "tune {a} job schedule to avoid overlap",
              "rollout regulatory change to {a} reports", "move {a} logs to central storage", "update dns entries for {a}"]
CR_PLAN = ["deploy in maintenance window, smoke test, handover to support", "stop services, apply change, start services, validate",
           "blue green switch with traffic shift in 3 steps", "apply on dr first then production", "run script, verify counts, sign off"]
CR_ROLLBACK = ["restore previous version from backup", "revert config and restart", "switch traffic back to old stack",
               "run reverse script", "restore snapshot taken before change"]


def noisy(text, rng):
    """Make text look typed in a hurry."""
    if rng.random() < 0.35:
        text = text.lower()
    if rng.random() < 0.25:
        for word, bad in TYPOS.items():
            if word in text and rng.random() < 0.5:
                text = text.replace(word, bad, 1)
    extra = rng.choice(FILLER)
    if extra:
        text = f"{text}. {extra}" if rng.random() < 0.7 else f"{extra} - {text}"
    return text.strip()


def stamp(rng):
    day = START + timedelta(days=rng.randrange((END - START).days + 1))
    # more incidents on weekdays and around month end
    while day.weekday() >= 5 and rng.random() < 0.6:
        day = START + timedelta(days=rng.randrange((END - START).days + 1))
    return day.replace(hour=rng.randrange(24), minute=rng.randrange(60), second=0)


def build_changes(n, rng):
    rows = []
    for i in range(n):
        app = rng.choice(APP_NAMES)
        kind = rng.choices(list(CR_TYPES), list(CR_TYPES.values()))[0]
        raised = stamp(rng)
        lead = {"Standard": 2, "Normal": 7, "Emergency": 0, "Major": 21}[kind]
        scheduled = raised + timedelta(days=lead + rng.randrange(3), hours=rng.randrange(1, 6))
        status = rng.choices(["Closed - successful", "Closed - rolled back", "Rejected", "Cancelled", "Scheduled"],
                             [0.84, 0.06, 0.04, 0.03, 0.03])[0]
        if scheduled > END + timedelta(days=30):
            status = "Scheduled"
        risk = {"Standard": "Low", "Normal": "Medium", "Emergency": "High", "Major": "High"}[kind]
        reason = rng.choice(CR_REASONS).format(a=app)
        rows.append({
            "cr_id": f"CHG{200000 + i}", "raised_by": rng.choice(PEOPLE), "raised_at": raised, "application": app,
            "owner_team": APPS[app][0], "change_type": kind, "risk": risk, "description": noisy(reason, rng),
            "implementation_plan": noisy(rng.choice(CR_PLAN), rng), "rollback_plan": noisy(rng.choice(CR_ROLLBACK), rng),
            "approver": rng.choice(ENGINEERS), "scheduled_for": scheduled, "status": status,
            "post_change_notes": noisy("completed in window, no issues" if status == "Closed - successful" else
                                       "backed out, see linked incident" if status == "Closed - rolled back" else "", rng)
            if status.startswith("Closed") else "",
        })
    return pd.DataFrame(rows)


def build_incidents(n, rng, changes):
    deploy_changes = changes[changes.status.isin(["Closed - successful", "Closed - rolled back"])]
    rows = []
    for i in range(n):
        key = rng.choices(list(CAUSES), [8, 8, 4, 8, 14, 10, 8, 6, 6, 6])[0]
        category, causes, fixes, symptoms = CAUSES[key]
        app = rng.choice(APP_NAMES)
        impacted = [app] + rng.sample([a for a in APP_NAMES if a != app], rng.choice([0, 0, 0, 1, 1, 2, 3]))
        sev = rng.choices(list(SEVERITY), [v[1] for v in SEVERITY.values()])[0]
        if APPS[app][1] == 3 and sev in {"P1", "P2"}:
            sev = "P3"
        opened = stamp(rng)
        sla = SEVERITY[sev][0]
        took = max(0.3, rng.lognormvariate(np.log(sla * 0.55), 0.6))
        status = "Resolved" if rng.random() > 0.015 else rng.choice(["Open", "Pending vendor"])
        change = ""
        if key == "deploy" and len(deploy_changes) and rng.random() < 0.8:
            change = deploy_changes.iloc[rng.randrange(len(deploy_changes))].cr_id
        cause = rng.choice(causes)
        rows.append({
            "ticket_id": f"INC{500000 + i}", "opened_at": opened, "reported_by": rng.choice(PEOPLE),
            "reported_via": rng.choice(CHANNELS), "application": app, "applications_impacted": ", ".join(impacted),
            "severity": sev, "category": category, "status": status,
            "short_description": noisy(f"{app} {rng.choice(symptoms)}", rng).lower() if rng.random() < 0.5 else f"{app}: {rng.choice(symptoms)}",
            "description": noisy(f"{rng.choice(symptoms)} on {app}, started around {opened.strftime('%H:%M')}. "
                                 f"{len(impacted)} apps affected" if len(impacted) > 1 else f"{rng.choice(symptoms)} on {app}", rng),
            "root_cause": noisy(cause, rng) if status == "Resolved" else "",
            "resolution": noisy(rng.choice(fixes), rng) if status == "Resolved" else "",
            "resolved_by": rng.choice(ENGINEERS) if status == "Resolved" else "",
            "resolved_at": (opened + timedelta(hours=took)) if status == "Resolved" else pd.NaT,
            "sla_hours": sla, "related_change": change,
        })
    df = pd.DataFrame(rows)
    df["resolution_hours"] = ((df.resolved_at - df.opened_at).dt.total_seconds() / 3600).round(1)
    df["sla_breached"] = np.where(df.resolution_hours.isna(), "", np.where(df.resolution_hours > df.sla_hours, "Yes", "No"))
    return df.sort_values("opened_at").reset_index(drop=True)


def build_service_levels(incidents, rng):
    days = pd.date_range(START, END)
    rows = []
    hit = incidents[incidents.severity.isin(["P1", "P2"])].assign(day=lambda d: d.opened_at.dt.normalize())
    lost = hit.groupby(["day", "application"]).resolution_hours.sum().to_dict()
    for day in days:
        for app, (team, tier) in APPS.items():
            minutes_down = min(1440, lost.get((day, app), 0) * 60 * 0.4 + (rng.random() < 0.03) * rng.randrange(1, 12))
            rows.append({"date": day, "application": app, "owner_team": team, "tier": tier,
                         "downtime_minutes": round(minutes_down, 1),
                         "availability_pct": round(100 * (1 - minutes_down / 1440), 3),
                         "transactions": int(rng.lognormvariate(11 if tier == 1 else 9, 0.3))})
    return pd.DataFrame(rows)


def policy_pdf(path):
    sections = [
        ("1. Purpose and scope", "This policy sets how production incidents are logged, prioritised, escalated, resolved and reviewed "
         "for all applications in the Application Inventory. It applies to every engineer, the service desk and all vendors "
         "who support production services of Harbourlight Bank."),
        ("2. Severity levels", "P1 Critical: a tier 1 service is unavailable or customers cannot transact. Resolve within 4 hours. "
         "P2 High: a tier 1 service is degraded, or a tier 2 service is unavailable. Resolve within 8 hours. "
         "P3 Medium: a limited number of users are affected and a workaround exists. Resolve within 3 days (72 hours). "
         "P4 Low: a cosmetic issue or a request for information. Resolve within 10 days (240 hours)."),
        ("3. Logging a ticket", "Every incident must have a ticket before work starts. The ticket records who raised it, who reported it, "
         "when it started, the application and every other application impacted, the symptom in the reporter's words, "
         "and the severity. Do not wait for the cause to be known before raising the ticket."),
        ("4. Escalation", "A P1 incident is escalated to the Incident Manager immediately and to the Head of Technology Operations "
         "after 60 minutes without a workaround. A P2 incident is escalated to the Incident Manager after 2 hours. "
         "Regulators are notified within 1 hour when a P1 incident affects customer funds or reportable systems."),
        ("5. Resolution and closure", "A ticket may be resolved only when the root cause and the resolution are written in full sentences. "
         "Entries such as 'fixed' or 'restarted' are not accepted. The reporter must confirm the service is working "
         "before the ticket is closed. Tickets with no confirmation are closed automatically after 5 working days."),
        ("6. Post-incident review", "A post-incident review is mandatory for every P1 and every P2 that breaches its SLA. "
         "The review is held within 5 working days, names an owner for each action, and is filed with the ticket. "
         "Actions are tracked until closed and reported in the quarterly operations review."),
        ("7. Link to change management", "Where an incident is caused by a change, the change request number is recorded on the ticket. "
         "Two or more incidents caused by the same type of change in a quarter trigger a review of the change type. "
         "Emergency changes need approval from the Incident Manager and are reviewed afterwards."),
    ]
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    page.insert_text((72, y), "Production Incident Management Policy", fontsize=18, fontname="hebo")
    y += 22
    page.insert_text((72, y), "Harbourlight Bank - Technology Operations - Version 3.2, effective 1 January 2025", fontsize=9)
    y += 30
    for heading, body in sections:
        words, lines, line = body.split(), [], ""
        for word in words:
            if len(line) + len(word) > 92:
                lines.append(line)
                line = ""
            line += word + " "
        lines.append(line)
        need = 24 + 13 * len(lines) + 10
        if y + need > 770:
            page = doc.new_page()
            y = 72
        page.insert_text((72, y), heading, fontsize=12, fontname="hebo")
        y += 18
        for text in lines:
            page.insert_text((72, y), text.strip(), fontsize=10)
            y += 13
        y += 12
    doc.save(path)


def ops_review_pptx(path, incidents, changes):
    from pptx import Presentation
    from pptx.util import Pt
    q = incidents[(incidents.opened_at >= "2025-04-01") & (incidents.opened_at < "2025-07-01")]
    top_app = q.application.value_counts()
    cr = changes[(changes.raised_at >= "2025-04-01") & (changes.raised_at < "2025-07-01")]
    rolled = int((cr.status == "Closed - rolled back").sum())
    breached = int((q.sla_breached == "Yes").sum())
    causes = q.category.value_counts()
    slides = [
        ("Operations review - Q2 2025", ["Harbourlight Bank, Technology Operations", "Production incidents and changes, 1 April to 30 June 2025"]),
        ("Headline numbers", [f"{len(q):,} incidents raised in the quarter", f"{int((q.severity == 'P1').sum())} P1 and {int((q.severity == 'P2').sum())} P2 incidents",
                              f"{breached:,} incidents breached their SLA ({breached / len(q):.1%})", f"{len(cr):,} change requests raised, {rolled} rolled back"]),
        ("Where incidents came from", [f"{name}: {count:,} incidents" for name, count in top_app.head(4).items()]),
        ("Root cause categories", [f"{name}: {count:,}" for name, count in causes.head(5).items()]),
        ("Change and incident link", [f"{int((q.related_change != '').sum())} incidents were linked to a change request",
                                      "Releases remain the largest single cause of linked incidents", "Action: tighten pre-release checks for tier 1 applications"]),
        ("Actions for next quarter", ["Certificate expiry calendar owned by Infrastructure, due 31 July 2025",
                                      "Connection pool alerts for Internet Banking and Payments Hub, due 15 August 2025",
                                      "Post-incident reviews completed within 5 working days for every P1"]),
    ]
    deck = Presentation()
    for title, bullets in slides:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = title
        body = slide.placeholders[1].text_frame
        body.text = bullets[0]
        for text in bullets[1:]:
            body.add_paragraph().text = text
        for p in body.paragraphs:
            p.font.size = Pt(20)
        slide.notes_slide.notes_text_frame.text = f"Speaker notes: {title}."
    deck.save(path)
    return {"incidents": len(q), "breached": breached, "changes": len(cr), "rolled": rolled,
            "top": top_app.index[0], "top_n": int(top_app.iloc[0]), "p1": int((q.severity == "P1").sum()),
            "linked": int((q.related_change != "").sum())}


def questions(incidents, changes, facts):
    """The evaluation set: every answer is computed from the generated files, so it cannot drift."""
    inc, chg = incidents, changes
    resolved = inc[inc.status == "Resolved"]
    ticket = resolved[resolved.severity == "P1"].iloc[3]
    linked = resolved[resolved.related_change != ""].iloc[5]
    cr = chg.iloc[1234]
    p1_2025 = int(((inc.severity == "P1") & (inc.opened_at.dt.year == 2025)).sum())
    top_app = inc.application.value_counts()
    emergency = int((chg.change_type == "Emergency").sum())
    breached = int((inc.sla_breached == "Yes").sum())
    pdf, pptx, xlsx, csv, pq = ("incident_management_policy.pdf", "ops_review_2025Q2.pptx", "incidents.xlsx",
                                "change_requests.csv", "service_levels.parquet")

    def q(qid, tag, text, source, *fact, kind="fact lookup (single document)"):
        return {"id": qid, "query": text, "tags": [kind, tag],
                "expected_output": {"facts": list(fact), "sources": [{"document": source}]}}

    return {"dataset_id": "chunking-demo-v1", "synthetic": True, "queries": [
        q("cd-01", "pdf", "How quickly must a P1 incident be resolved?", pdf, "4 hours"),
        q("cd-02", "pdf", "When must regulators be notified of a P1 incident?", pdf, "within 1 hour"),
        q("cd-03", "pdf", "When is a post-incident review mandatory and how soon is it held?", pdf, "every P1", "5 working days"),
        q("cd-04", "pdf", "When is a ticket closed automatically?", pdf, "5 working days"),
        q("cd-05", "pdf", "What happens when two incidents come from the same type of change in a quarter?", pdf,
          "review of the change type"),
        q("cd-06", "pptx", "Which application had the most incidents in Q2 2025?", pptx, facts["top"], f"{facts['top_n']:,}"),
        q("cd-07", "pptx", "When is the certificate expiry calendar due?", pptx, "31 July 2025"),
        q("cd-08", "pptx", "How many change requests were raised in Q2 2025 and how many were rolled back?", pptx,
          f"{facts['changes']:,}", f"{facts['rolled']}"),
        q("cd-09", "excel", f"Who resolved incident {ticket.ticket_id} and when was it opened?", xlsx,
          ticket.resolved_by, kind="fact lookup (table row)"),
        q("cd-10", "excel", f"What was the root cause of incident {linked.ticket_id} and which change request is linked?", xlsx,
          linked.related_change, kind="cross-file (incident to change)"),
        q("cd-11", "csv", f"Who raised change request {cr.cr_id} and for which application?", csv,
          cr.raised_by, cr.application, kind="fact lookup (table row)"),
        q("cd-12", "excel", "Which applications were impacted in incident " + ticket.ticket_id + "?", xlsx,
          *[a.strip() for a in str(ticket.applications_impacted).split(",")], kind="fact lookup (table row)"),
        q("cd-13", "excel", "How many P1 incidents were opened in 2025?", xlsx, f"{p1_2025:,}", kind="aggregate (database)"),
        q("cd-14", "excel", "Which application has the most incidents overall, and how many?", xlsx,
          top_app.index[0], f"{int(top_app.iloc[0]):,}", kind="aggregate (database)"),
        q("cd-15", "excel", "How many incidents breached their SLA?", xlsx, f"{breached:,}", kind="aggregate (database)"),
        q("cd-16", "csv", "How many emergency change requests are there?", csv, f"{emergency:,}", kind="aggregate (database)"),
        q("cd-17", "parquet", "What is the tier of the Payments Hub and which team owns it?", pq, "Payments", kind="fact lookup (table row)"),
        q("cd-18", "pdf", "Within what time must a P2 incident be resolved, and what is the P3 target?", pdf,
          "8 hours", "3 days", kind="fact lookup (single document)"),
    ]}


GLOSSARY = """# Harbourlight Bank - production support data

One project, five files. They are linked by shared keys, so one question can use several of them.

| File | What a row is | Keys |
|---|---|---|
| incidents.xlsx, sheet `incidents` | one production incident ticket | `ticket_id` (INC...), `application`, `related_change` |
| incidents.xlsx, sheet `applications` | one application | `application`, `owner_team`, `tier` |
| change_requests.csv | one change request | `cr_id` (CHG...), `application` |
| service_levels.parquet | one application on one day | `application`, `date` |
| incident_management_policy.pdf, ops_review_2025Q2.pptx | rules and the quarterly review | - |

## How the files link
- `incidents.related_change` holds a `cr_id` from change_requests: the change that caused the incident. Join on `incidents.related_change = change_requests.cr_id`.
- `application` is the same name in incidents, change_requests, applications and service_levels. `applications_impacted` is a comma separated list of application names.
- `severity` P1 to P4 and the SLA hours (`sla_hours`) follow the policy PDF. `sla_breached` is Yes when `resolution_hours` is over `sla_hours`.
- `tier` 1 applications run 24x7. Downtime in service_levels comes from P1 and P2 incidents.

## Column meanings
- `reported_by` is the person who reported it; `reported_via` is the channel. `resolved_by` is the engineer who fixed it.
- `root_cause` and `resolution` are typed by people, so spelling and wording vary. Search them by meaning; count and filter with SQL.
- `change_type`: Standard, Normal, Emergency, Major. `status` of a change: Closed - successful, Closed - rolled back, Rejected, Cancelled, Scheduled.
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=80_000)
    parser.add_argument("--out", type=Path, default=ROOT)
    args = parser.parse_args()
    rng = random.Random(7)
    np.random.seed(7)
    args.out.mkdir(parents=True, exist_ok=True)

    changes = build_changes(max(1000, args.rows * 3 // 8), rng)
    incidents = build_incidents(args.rows, rng, changes)
    applications = pd.DataFrame([{"application": a, "owner_team": t, "tier": tier,
                                  "business_hours": "24x7" if tier == 1 else "Mon-Fri 07:00-20:00"} for a, (t, tier) in APPS.items()])

    with pd.ExcelWriter(args.out / "incidents.xlsx", engine="xlsxwriter", datetime_format="yyyy-mm-dd hh:mm") as xl:
        incidents.to_excel(xl, sheet_name="incidents", index=False)
        applications.to_excel(xl, sheet_name="applications", index=False)
        for sheet in xl.sheets.values():
            sheet.freeze_panes(1, 0)
    changes.to_csv(args.out / "change_requests.csv", index=False, date_format="%Y-%m-%d %H:%M")
    build_service_levels(incidents, rng).to_parquet(args.out / "service_levels.parquet", index=False)
    (args.out / "glossary.md").write_text(GLOSSARY, encoding="utf-8")
    policy_pdf(args.out / "incident_management_policy.pdf")
    facts = ops_review_pptx(args.out / "ops_review_2025Q2.pptx", incidents, changes)
    target = QUESTIONS if args.out == ROOT else args.out.parent / (args.out.name + "_questions.json")  # a trial never overwrites the real set
    target.write_text(json.dumps(questions(incidents, changes, facts), indent=2))
    print(f"incidents {len(incidents):,}  changes {len(changes):,}  Q2 facts {facts}")


if __name__ == "__main__":
    main()
