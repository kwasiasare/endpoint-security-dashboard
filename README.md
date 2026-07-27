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
                 app/Dockerfile, .dockerignore — EP-5 multi-stage container image
kql/             13 documented KQL queries against the custom tables
infra/           Bicep: Log Analytics + DCR/DCE, Function App, App Service, App Insights,
                 ACR + Container Apps (EP-5, modules/containerApps.bicep)
docker-compose.yml  EP-5 local demo-mode container run
.github/workflows/  ci.yml (ruff + pytest + bicep lint), deploy.yml (App Service, OIDC,
                 gated), image.yml (build + Trivy scan + ACR push, OIDC, gated)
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
   `AuditLog.Read.All` **and** `Directory.Read.All` — Microsoft Graph
   requires both together for app-only calls to `GET /auditLogs/signIns`,
   not `AuditLog.Read.All` alone), one for the dashboard's Easy Auth.
2. `az deployment group create -g <rg> -f infra/main.bicep -p infra/main.parameters.dev.json`
   (run `what-if` first — see `deploy.yml`).
3. Set `GRAPH_CLIENT_SECRET` (or switch to a certificate credential) on the
   Function App out-of-band — deliberately not in Bicep params.
4. Deploy `collectors/` and `app/` via `.github/workflows/deploy.yml`
   (`workflow_dispatch`, gated on the `dev`/`prod` GitHub Environments).

## Testing

```powershell
# collectors
cd collectors; py -3.11 -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\pytest -q    # 60 passed
.\.venv\Scripts\ruff check .  # All checks passed

# app (demo mode)
cd ..\app; py -3.11 -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
$env:DEMO_DATA="1"; .\.venv\Scripts\pytest -q   # 44 passed (incl. /healthz)
.\.venv\Scripts\ruff check .   # All checks passed

# container image (EP-5)
docker build -t secdash-web:local -f app\Dockerfile app   # 256MB
docker run --rm -d --name secdash-smoke -p 8000:8000 -e DEMO_DATA=1 secdash-web:local
curl http://127.0.0.1:8000/healthz   # {"status":"ok"}
trivy image --severity HIGH,CRITICAL --exit-code 1 --ignorefile app\.trivyignore secdash-web:local
docker stop secdash-smoke
```

CI (`.github/workflows/ci.yml`) runs both suites plus `az bicep build` on
every push/PR to `dev` and `master`.

## Containers (EP-5)

The dashboard (`app/`) is now containerized. Project 5 of the program
(`../05-containerization`, `aks-sandbox` repo) covers the Kubernetes stretch
goal — this repo owns the image, its registry, and its primary managed
runtime.

### Image

`app/Dockerfile` is a two-stage build:

1. **builder** (`python:3.11-slim`) creates an isolated venv at
   `/opt/venv` and installs `app/requirements.txt` into it.
2. **runtime** (fresh `python:3.11-slim`) copies only that venv plus the
   `app/app` package, strips the pip/setuptools/wheel bootstrapped by both
   `python -m venv` and the base image itself (never needed at runtime —
   only used to build the image), and runs as a non-root `appuser`
   (uid/gid 1000).

`HEALTHCHECK` hits the app's `/healthz` route (added in `app/app/main.py` —
a dependency-free liveness probe, no auth or data-source dependency) using
Python's stdlib `urllib` rather than `curl`, so no extra OS packages are
installed in the runtime stage.

**Locally verified** (Docker Desktop, this build):

```
docker build -t secdash-web:local -f app/Dockerfile app
# Image size: 256MB (target: < 300MB)
docker run --rm -d --name secdash-smoke -p 8000:8000 -e DEMO_DATA=1 secdash-web:local
curl http://127.0.0.1:8000/healthz   # {"status":"ok"}, HTTP 200
docker inspect secdash-smoke --format "{{.Config.User}}"   # appuser
docker stop secdash-smoke
```

`docker-compose.yml` (repo root) wraps the same build for a one-command
local demo run: `docker compose up --build`.

### Image CI (`.github/workflows/image.yml`)

`build-scan` (image build + Trivy) runs continuously — on every pull
request and every push to `dev`/`master` — since it needs no cloud
credentials. `push-acr` only runs on a manual `workflow_dispatch`, gated on
the target GitHub Environment (`dev`/`prod`) with required reviewers
configured in **Settings → Environments** as the approval gate, plus OIDC
federated credentials (no stored client secret) — that's the job that
actually needs Azure access.

- **Build:** `docker build -f app/Dockerfile app`.
- **Scan:** [Trivy](https://trivy.dev) (`aquasecurity/trivy-action`),
  `--severity HIGH,CRITICAL --exit-code 1` — the job fails the build on any
  un-ignored HIGH/CRITICAL finding.
- **Allow-list:** `app/.trivyignore` — verified locally (`trivy image
  --severity HIGH,CRITICAL secdash-web:local`, run as part of this build)
  to contain **12 documented CVE IDs**, every one an OS-level package in
  the `python:3.11-slim` base (perl, util-linux, gzip, libacl1, ncurses)
  with **no fix currently shipped by Debian** and **not exercised by the
  app** (single non-root `uvicorn` process; no shell, tar extraction, or
  Perl in the request path). See the file's header comment for the
  per-CVE rationale and the re-audit policy. Two other findings Trivy
  originally flagged (`wheel`, `jaraco.context`, vendored inside the base
  image's own system pip) were fixed by removal rather than allow-listed,
  since stripping unused system pip/setuptools was already happening for
  image-size reasons.
- **Push:** `az acr login` (OIDC) then `docker push` to
  `secdash<environment>acr.azurecr.io/secdash-web:<sha>` and `:latest` —
  registry name matches `infra/main.bicep`'s `acrName` naming formula
  exactly (documented in both places; keep them in sync if either changes).

### Infra (`infra/modules/containerApps.bicep`)

Extends `infra/main.bicep` (still the single naming source of truth — the
module receives every resource name as an explicit param, same convention
as every other module in this repo):

- **ACR** (Basic SKU, `adminUserEnabled: false` — identity-based pulls
  only).
- **Container Apps managed environment** (Consumption workload profile
  only — no dedicated profiles), wired to the existing Log Analytics
  workspace via `listKeys()` for its shared key, the same pattern
  `modules/functionApp.bicep` already uses for its storage account
  connection string.
- **Container App**: external ingress on port 8000, system-assigned
  managed identity, liveness/readiness probes against `/healthz`,
  `minReplicas: 0` (scale-to-zero when idle), `0.25` vCPU / `0.5Gi`
  memory. Defaults `containerImage` to Microsoft's public ACA quickstart
  image so the environment can be deployed before the first `image.yml`
  push; swap to the real ACR tag once one exists.
- **RBAC** (in `main.bicep`, alongside the existing DCR/workspace role
  assignments): the Container App's managed identity gets **AcrPull**
  scoped to just this ACR, and **Log Analytics Reader** scoped to just
  the workspace — identical shape to the existing web app's role
  assignment, since it's the same FastAPI app.

Validated with `az bicep build --file infra/main.bicep` (compiles clean,
only the same class of length warnings already present for
`functionStorageAccountName`) — **not deployed**, no cloud calls made as
part of this build.

`modules/appService.bicep` (the existing Linux App Service) is left in
place for now — see "ACA vs AKS" below for why the App Service isn't
deleted yet, and the TODOs for the follow-through once ACA is validated
against a real subscription.

### ACA vs AKS — the decision

**Deployed here: Azure Container Apps (consumption).** For a single
stateless FastAPI service with no need for custom networking, sidecars,
or fine-grained scheduling control, ACA gives everything that matters —
managed ingress, scale-to-zero, managed identity, KEDA-based autoscaling —
without owning a control plane, node pools, or upgrade cadence. Zero
idle-cost floor (consumption plan) fits a portfolio project's budget far
better than AKS's per-node bill, which keeps accruing whether or not
anyone is looking at the dashboard.

**AKS stretch goal (`aks-sandbox` repo, `05-containerization`
project):** built to demonstrate the skill, not because this workload
needs it. AKS earns its keep when you have *multiple* services that need
to share a cluster's networking/RBAC boundary, workloads needing
DaemonSets/StatefulSets/custom schedulers/service mesh, or an
organization standardizing all workloads on one Kubernetes control plane
regardless of individual service shape. None of that applies to one
dashboard — hence "1-node AKS sandbox: deploy, capture evidence, tear
down same day" rather than a running production cluster.

**Rule of thumb applied:** reach for Container Apps first for anything
that's "a container that needs to run and be reachable"; reach for AKS
when the *platform* requirements (not any single app) demand
Kubernetes-specific primitives, or when you're already operating a
cluster and marginal-cost of one more workload beats managing another
platform.

**Not yet done (see TODOs below):** actually deploying ACA from the
pipeline and retiring the App Service — this build only adds and
locally validates the Bicep/CI/image, per the plan's constraint that
cloud deployment stays out of scope until the user provisions credentials
and a resource group.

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
  `deploy.yml`; add required reviewers to the `dev`/`prod` GitHub
  Environments for the approval gate.
- Capture screenshots for the README once you've reviewed the app in demo
  mode.
- Consider whether `security/secureScores` needs its own dashboard view
  (currently only a home-page sparkline) — the plan's 5 core views don't
  list it explicitly, but the collector and KQL query already exist.
- **EP-5 (Containers):** same "not run against a real subscription" caveat
  applies to `image.yml` and `infra/modules/containerApps.bicep` — only
  local `docker build`/`docker run`/Trivy and `az bicep build` were
  exercised. Once you provision the OIDC service principal for `image.yml`
  (can reuse `deploy.yml`'s, same `AZURE_CLIENT_ID`/`AZURE_TENANT_ID`/
  `AZURE_SUBSCRIPTION_ID` GitHub Environment variables) and deploy
  `infra/main.bicep`: (1) run `image.yml` to get a real image in ACR, (2)
  redeploy `main.bicep` with `containerImage` pointed at that tag, (3)
  once the Container App is confirmed serving traffic correctly, remove
  `modules/appService.bicep` and its role assignment from `main.bicep` and
  retire the App Service resource — the plan's story 3 acceptance
  criterion ("old hosting retired") is deliberately **not** done yet since
  it's destructive and unverifiable without a real deployment.
- The `aks-sandbox` repo (`../05-containerization`) covers the AKS stretch
  goal: Helm chart, 1-node AKS Bicep, deploy/teardown scripts. Also not
  exercised against a real subscription — see that repo's README.
