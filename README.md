# Security Reporting Dashboard (EP-4)

A live security posture dashboard over Intune + Defender data — the reporting
layer a security-focused endpoint engineer wishes the portal had. Built as
project 4 of the [engineering-portfolio](../../README.md) program.

**Status:** collectors, dashboard app, KQL library, infra, and CI are built
and tested locally. Cloud deployment and end-to-end testing against a real
tenant are **not** part of this build — see [TODOs for the user](#todos-for-the-user).

## Architecture

```mermaid
flowchart LR
    subgraph Entra["Microsoft Entra / Intune / Defender (dev tenant)"]
        Graph["Microsoft Graph\nv1.0 REST API"]
    end

    subgraph Collectors["collectors/ — Azure Functions (Python, v2 model)"]
        C1["CollectDeviceCompliance\n(+ derived stale devices)"]
        C2["CollectDefenderAlerts"]
        C3["CollectSecureScore"]
        C4["CollectSignInFailures"]
        WM[("Blob storage\nwatermark + dedup state")]
    end

    subgraph LA["Log Analytics workspace"]
        DCE["Data Collection\nEndpoint"]
        DCR["Data Collection Rule\n(5 streams)"]
        T1[(SecDeviceCompliance_CL)]
        T2[(SecDefenderAlerts_CL)]
        T3[(SecSecureScore_CL)]
        T4[(SecStaleDevices_CL)]
        T5[(SecSignInFailures_CL)]
        T6[(IdentityAutomationAudit_CL\nowned by EP-1)]
    end

    subgraph App["app/ — FastAPI dashboard (Jinja2 + vendored Chart.js)"]
        Web["Server-rendered pages:\ncompliance, ASR, alerts,\nstale devices, CA failures,\nautomation activity"]
    end

    Graph --> C1 & C2 & C3 & C4
    C1 & C2 & C3 & C4 -- watermark/dedup --> WM
    C1 & C2 & C3 & C4 -- Logs Ingestion API --> DCE --> DCR
    DCR --> T1 & T2 & T3 & T4 & T5

    Web -- KQL via azure-monitor-query --> T1 & T2 & T3 & T4 & T5 & T6

    User(["Browser\n(Entra-authenticated via Easy Auth)"]) --> Web
```

**Infra (`infra/`, Bicep):** Log Analytics workspace + custom tables + DCE/DCR,
Function App (Consumption, Linux, Python 3.11) with its storage account,
App Service (Linux, Python 3.11, container-ready for P5) with Easy Auth,
workspace-based Application Insights. Managed-identity RBAC only — the
collector function gets **Monitoring Metrics Publisher** scoped to just its
DCR, the web app gets **Log Analytics Reader** scoped to just the workspace.
No secrets in Bicep parameters.

## Repository layout

```
collectors/     Azure Functions app — 4 timer-triggered collectors (5 tables; stale
                 devices is derived from the same pull as compliance)
app/             FastAPI dashboard — server-rendered pages, demo mode, live mode
kql/             13 documented KQL queries against the custom tables
infra/           Bicep: Log Analytics + DCR/DCE, Function App, App Service, App Insights
.github/workflows/  ci.yml (ruff + pytest + bicep lint), deploy.yml (OIDC, gated)
```

## Collectors

| Function | Schedule | Source | Table | Notes |
|---|---|---|---|---|
| `CollectDeviceCompliance` | hourly `:00` | `GET /deviceManagement/managedDevices` | `SecDeviceCompliance_CL` | Full snapshot every run |
| *(same run, derived)* | — | same pull, filtered | `SecStaleDevices_CL` | Devices with `lastSyncDateTime` older than `STALE_DEVICE_THRESHOLD_DAYS` (default 30) |
| `CollectDefenderAlerts` | hourly `:05` | `GET /security/alerts_v2` | `SecDefenderAlerts_CL` | Incremental via watermark; deduped by `AlertId` |
| `CollectSecureScore` | hourly `:10` | `GET /security/secureScores` | `SecSecureScore_CL` | Latest item; one summary row + one row per control |
| `CollectSignInFailures` | hourly `:15` | `GET /auditLogs/signIns` (`status/errorCode ne 0`) | `SecSignInFailures_CL` | Incremental via watermark with a 26h lookback overlap; deduped by `SignInId` |

All four functions share `shared/graph_client.py` (retrying, paginating
Graph REST wrapper) and `shared/logs_ingestion.py` (batching, retrying Logs
Ingestion API wrapper). `shared/watermark.py` persists a per-collector
last-run timestamp + a bounded recent-ID cache to a blob container, used for
incremental Graph filters and dedup on the two event-style feeds.

### Design decision: ASR rule hits

The plan calls for an "ASR hits by rule" dashboard view, but Microsoft
Defender's per-rule Attack Surface Reduction telemetry lives in **Advanced
Hunting** (`DeviceEvents`), which needs a separate API/license track not
assumed to be available in every dev tenant. Instead, `CollectDefenderAlerts`
tags any alert with `category == attackSurfaceReductionRule` with an
`AsrRuleName` extracted from its title (see
`collectors/collectors_impl/defender_alerts.py`), and the ASR view is built
from that. This is a documented approximation, not a full ASR audit feed —
counts will under-represent actual ASR activity in tenants where blocked
events don't also raise a security alert. **TODO for the user:** if
Advanced Hunting API access is available in the dev tenant, add a dedicated
collector against it and switch the ASR view to that.

## Dashboard app

FastAPI + Jinja2, server-rendered, Chart.js **vendored locally**
(`app/app/static/js/chart.umd.min.js`, MIT-licensed, v4.4.4 — no CDN).
Chart colors follow a validated, colorblind-safe palette (categorical hues in
fixed order, status colors reserved for severity/compliance state); see
`app/app/static/css/style.css` for the token definitions.

Pages: Overview, Compliance Trend, ASR Hits by Rule, Alert Severity Mix,
Stale Devices, CA Failure Hotspots, Automation Activity.

Data access is behind `app/app/data/interface.py`
(`SecurityDataSource` protocol), with two implementations:

- `app/app/data/live.py` — `azure-monitor-query`'s `LogsQueryClient`
  against the Log Analytics workspace (managed identity in production).
- `app/app/data/demo.py` — reads static fixture JSON from `app/app/fixtures/`
  (regenerate with `python scripts/generate_demo_fixtures.py`, seeded/deterministic).

Which one is used is controlled entirely by the `DEMO_DATA` env var — see
[Demo mode](#demo-mode) below.

### Auth

- **Cloud:** Azure App Service Easy Auth (`infra/modules/appService.bicep`,
  `authsettingsV2`) with Entra ID as the only identity provider and
  `unauthenticatedClientAction: RedirectToLoginPage`. The platform rejects
  unauthenticated requests before they reach the app — there's no
  OAuth/OIDC code in `app/`, only a thin reader (`app/app/auth.py`) for the
  `X-MS-CLIENT-PRINCIPAL-NAME` header Easy Auth injects, used to show
  "Signed in as ..." in the nav bar.
- **Demo mode:** auth is bypassed entirely (`CurrentUser(display_name="Demo User")`).
  This is intentional — demo mode must never be enabled on a deployed,
  internet-reachable instance.

## Demo mode

The dashboard runs **fully offline** against realistic fixture data — no
Azure credentials, no network calls, no Log Analytics workspace required.

```powershell
cd app
py -3.11 -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
$env:DEMO_DATA = "1"
.\.venv\Scripts\uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000/. Every page loads (verified: `GET /`,
`/compliance`, `/asr`, `/alerts`, `/stale-devices`, `/ca-failures`,
`/automation` all return `200` in demo mode — see the test run below), and a
"Demo data" badge appears in the header so it's never mistaken for a live
tenant. Fixtures are regenerated with
`python scripts/generate_demo_fixtures.py` (seeded, deterministic output).

## KQL query library

13 documented queries in `kql/`, each with a header comment stating the
question it answers, the table(s) it queries, and the expected output shape.
See `kql/README.md` for the full index. Queries 10–11 (automation activity)
assume `IdentityAutomationAudit_CL`'s schema from the EP-1 plan since EP-1
hadn't shipped its committed schema at build time — reconcile column names
once it does.

## Licensing caveats for Defender data

- `security/alerts_v2` and `security/secureScores` require **Microsoft
  Defender for Endpoint Plan 1 or 2** (or Microsoft 365 E5 / E5 Security) on
  the tenant, plus the app registration holding `SecurityEvents.Read.All`
  and `SecurityAlert.Read.All` (or the unified `SecurityIncident.Read.All`)
  Graph application permissions with admin consent.
- Advanced Hunting (`DeviceEvents`, needed for true per-rule ASR telemetry —
  see the design decision above) requires the same Defender for Endpoint
  license plus `ThreatHunting.Read.All`, and is **not** used by this build.
- `deviceManagement/managedDevices` and `auditLogs/signIns` require Intune
  and Entra ID P1/P2 licensing respectively, already assumed present from
  earlier projects in this program (EP-1, EP-2).
- **Verify actual license/API availability in the target dev tenant before
  first deploy** — the plan flags this as a risk at story 1; if Defender
  data isn't available, the compliance/stale-device/sign-in views still work
  standalone and the alert/ASR/secure-score views should be scoped out or
  clearly marked unavailable.

## Setup (cloud, once the user provisions credentials)

Not exercised in this build — see [TODOs for the user](#todos-for-the-user).
Outline:

1. Register two Entra app registrations: one for the collectors (Graph
   app-only, client-credentials — `DeviceManagementManagedDevices.Read.All`,
   `SecurityEvents.Read.All`, `SecurityAlert.Read.All`,
   `AuditLog.Read.All`), one for the dashboard's Easy Auth.
2. `az deployment group create -g <rg> -f infra/main.bicep -p infra/main.parameters.dev.json`
   (run `what-if` first — see `deploy.yml`).
3. Set `GRAPH_CLIENT_SECRET` (or switch to a certificate credential) on the
   Function App out-of-band — deliberately not in Bicep params.
4. Deploy `collectors/` and `app/` via `.github/workflows/deploy.yml`
   (`workflow_dispatch`, gated on the `dev`/`production` GitHub Environments).

## Testing

```powershell
# collectors
cd collectors; py -3.11 -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\pytest -q    # 47 passed
.\.venv\Scripts\ruff check .  # All checks passed

# app (demo mode)
cd ..\app; py -3.11 -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
$env:DEMO_DATA="1"; .\.venv\Scripts\pytest -q   # 30 passed
.\.venv\Scripts\ruff check .   # All checks passed
```

CI (`.github/workflows/ci.yml`) runs both suites plus `az bicep build` on
every push/PR to `dev` and `master`.

## Screenshots

_TODO: capture and embed screenshots of each of the 7 dashboard pages
running in demo mode once the user reviews the app locally —
`docs/screenshots/overview.png`, `compliance.png`, `asr.png`, `alerts.png`,
`stale-devices.png`, `ca-failures.png`, `automation.png`._

## TODOs for the user

- **Cloud deployment was explicitly out of scope for this build.** Nothing
  in `infra/`, `collectors/`, or `deploy.yml` has been run against a real
  Azure subscription or Graph tenant — only local unit tests and a local
  demo-mode run of the app.
- Verify Defender for Endpoint licensing/API onboarding in the dev tenant
  (plan risk from story 1) before the first live collector run.
- Register the two Entra app registrations (collectors Graph app, dashboard
  Easy Auth app) and fill in `infra/main.parameters.dev.json` /
  `main.parameters.prod.json` (currently placeholder GUIDs).
- Reconcile `IdentityAutomationAudit_CL`'s assumed schema (kql 10–11,
  `app/app/data/live.py`'s `_AUTOMATION_*_QUERY` constants) against EP-1's
  real audit table once that project ships.
- Wire up `AZURE_CLIENT_ID` / `AZURE_TENANT_ID` / `AZURE_SUBSCRIPTION_ID` as
  GitHub Environment variables and configure OIDC federated credentials for
  `deploy.yml`; add required reviewers to the `dev`/`production` GitHub
  Environments for the approval gate.
- Capture screenshots for the README once you've reviewed the app in demo
  mode.
- Consider whether `security/secureScores` needs its own dashboard view
  (currently only a home-page sparkline) — the plan's 5 core views don't
  list it explicitly, but the collector and KQL query already exist.
