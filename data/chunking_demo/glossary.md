# Harbourlight Bank - production support data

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
