# KQL query library

Thirteen documented Log Analytics queries against the custom tables written
by the `collectors/` app. Each `.kql` file starts with a header comment
answering:

- **Question** it answers
- **Table(s)** it queries
- **Expected output** shape

| # | File | Used by |
|---|------|---------|
| 01 | `01_compliance_trend.kql` | Dashboard — compliance trend chart |
| 02 | `02_asr_hits_by_rule.kql` | Dashboard — ASR hits by rule chart |
| 03 | `03_alert_severity_mix.kql` | Dashboard — alert severity mix chart |
| 04 | `04_stale_devices.kql` | Dashboard — stale devices table |
| 05 | `05_ca_failure_hotspots.kql` | Dashboard — CA failure hotspots table |
| 06 | `06_secure_score_trend.kql` | Dashboard — secure score sparkline |
| 07 | `07_top_noncompliant_reasons.kql` | Ad hoc ops query |
| 08 | `08_alerts_by_category.kql` | Ad hoc ops query |
| 09 | `09_signin_failures_by_app.kql` | Ad hoc ops query |
| 10 | `10_automation_activity_summary.kql` | Dashboard — automation activity page |
| 11 | `11_automation_recent_failures.kql` | Dashboard — automation activity page |
| 12 | `12_collector_health.kql` | Ops/on-call — collector freshness check |
| 13 | `13_encryption_coverage.kql` | Ad hoc ops query |

## Running these

In the Azure Portal: Log Analytics workspace → Logs, paste a query, run.
Via CLI: `az monitor log-analytics query --workspace <workspace-id> --analytics-query @kql/01_compliance_trend.kql`.

## Note on queries 10 and 11

`IdentityAutomationAudit_CL` is owned by the EP-1 Identity Lifecycle
Automation project, which had not shipped its committed table schema at the
time this project was built. The column names used here
(`ActionType`, `TargetUPN`, `Outcome`, `DetailMessage`) are a reasonable
placeholder based on the audit table described in that project's plan.
**Reconcile against the real schema once EP-1 ships** — see the project
README's "TODOs for the user" section.
