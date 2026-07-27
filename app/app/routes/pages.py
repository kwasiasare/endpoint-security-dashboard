"""Server-rendered dashboard pages (Jinja2 + vendored Chart.js)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.auth import CurrentUser, get_current_user
from app.config import AppSettings, get_settings
from app.data import get_data_source
from app.data.interface import SecurityDataSource

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))

DataSourceDep = Annotated[SecurityDataSource, Depends(get_data_source)]
CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
SettingsDep = Annotated[AppSettings, Depends(get_settings)]

NAV_ITEMS = [
    ("/", "Overview"),
    ("/compliance", "Compliance Trend"),
    ("/asr", "ASR Hits"),
    ("/alerts", "Alert Severity"),
    ("/stale-devices", "Stale Devices"),
    ("/ca-failures", "CA Failure Hotspots"),
    ("/automation", "Automation Activity"),
]


def _base_context(request: Request, user: CurrentUser, settings: AppSettings, active_path: str) -> dict:
    return {
        "request": request,
        "user": user,
        "app_title": settings.app_title,
        "demo_mode": settings.demo_mode,
        "nav_items": NAV_ITEMS,
        "active_path": active_path,
    }


@router.get("/", response_class=HTMLResponse)
def index(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    # Four independent reads. In live mode each is its own Log Analytics
    # query (a network round trip); running them concurrently instead of
    # sequentially keeps this page's latency to ~1 round trip instead of 4.
    # Cheap and safe in demo mode too (in-process fixture reads).
    with ThreadPoolExecutor(max_workers=4) as executor:
        compliance_future = executor.submit(data.compliance_trend, days=14)
        severity_mix_future = executor.submit(data.alert_severity_mix)
        stale_future = executor.submit(data.stale_devices)
        score_trend_future = executor.submit(data.secure_score_trend, days=30)

        compliance = compliance_future.result()
        severity_mix = severity_mix_future.result()
        stale = stale_future.result()
        score_trend = score_trend_future.result()

    latest_compliance_pct = compliance[-1]["compliance_percentage"] if compliance else None
    latest_score_pct = score_trend[-1]["percentage_score"] if score_trend else None
    high_severity_open = next(
        (row["open_alerts"] for row in severity_mix if row["severity"] == "high"), 0
    )

    context = _base_context(request, user, settings, "/")
    context.update(
        {
            "latest_compliance_pct": latest_compliance_pct,
            "latest_score_pct": latest_score_pct,
            "high_severity_open": high_severity_open,
            "stale_device_count": len(stale),
            "score_trend": score_trend,
        }
    )
    return templates.TemplateResponse(request, "index.html", context)


@router.get("/compliance", response_class=HTMLResponse)
def compliance_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    rows = data.compliance_trend(days=14)
    context = _base_context(request, user, settings, "/compliance")
    context["rows"] = rows
    return templates.TemplateResponse(request, "compliance.html", context)


@router.get("/asr", response_class=HTMLResponse)
def asr_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    rows = sorted(data.asr_hits_by_rule(), key=lambda r: r["current_hits"], reverse=True)[:10]
    context = _base_context(request, user, settings, "/asr")
    context["rows"] = rows
    return templates.TemplateResponse(request, "asr.html", context)


@router.get("/alerts", response_class=HTMLResponse)
def alerts_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    order = {"high": 0, "medium": 1, "low": 2, "informational": 3}
    rows = sorted(data.alert_severity_mix(), key=lambda r: order.get(r["severity"], 99))
    context = _base_context(request, user, settings, "/alerts")
    context["rows"] = rows
    return templates.TemplateResponse(request, "alerts.html", context)


@router.get("/stale-devices", response_class=HTMLResponse)
def stale_devices_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    rows = data.stale_devices()
    context = _base_context(request, user, settings, "/stale-devices")
    context["rows"] = rows
    return templates.TemplateResponse(request, "stale_devices.html", context)


@router.get("/ca-failures", response_class=HTMLResponse)
def ca_failures_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    rows = data.ca_failure_hotspots()
    context = _base_context(request, user, settings, "/ca-failures")
    context["rows"] = rows
    return templates.TemplateResponse(request, "ca_failures.html", context)


@router.get("/automation", response_class=HTMLResponse)
def automation_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    summary = data.automation_activity_summary()
    failures = data.automation_recent_failures()
    context = _base_context(request, user, settings, "/automation")
    context.update({"summary": summary, "failures": failures})
    return templates.TemplateResponse(request, "automation.html", context)
