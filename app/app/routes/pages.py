"""Server-rendered dashboard pages (Jinja2 + vendored Chart.js)."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Any, TypeVar

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.auth import CurrentUser, get_current_user
from app.config import AppSettings, get_settings
from app.data import get_data_source
from app.data.interface import SecurityDataSource

logger = logging.getLogger("app.routes.pages")

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))

DataSourceDep = Annotated[SecurityDataSource, Depends(get_data_source)]
CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
SettingsDep = Annotated[AppSettings, Depends(get_settings)]

T = TypeVar("T")


def _safe_panel(name: str, fn, default: T) -> T:
    """Run a single panel's data fetch, returning ``default`` (and logging)
    on failure instead of propagating — so one Log Analytics query being
    slow/down doesn't blank out an entire page that also renders several
    other, independent panels."""
    try:
        return fn()
    except Exception:
        logger.exception("Panel %r failed to load; rendering its empty state instead", name)
        return default


def _nav_items(settings: AppSettings) -> list[tuple[str, str]]:
    items = [
        ("/", "Overview"),
        ("/compliance", "Compliance Trend"),
        ("/asr", "ASR Hits"),
        ("/alerts", "Alert Severity"),
        ("/stale-devices", "Stale Devices"),
        ("/ca-failures", "CA Failure Hotspots"),
    ]
    # IdentityAutomationAudit_CL (EP-1) isn't guaranteed to be provisioned in
    # every environment yet — keep the nav item off unless explicitly enabled.
    if settings.automation_page_enabled:
        items.append(("/automation", "Automation Activity"))
    return items


def _data_as_of(data: SecurityDataSource) -> dict[str, Any] | None:
    """The staleest successful collector run across all tables, shown in the
    page header so a viewer can tell at a glance how fresh the numbers are.
    Returns None (header omitted) if health can't be determined at all."""
    health = _safe_panel("collector_health", data.collector_health, default=[])
    if not health:
        return None
    stalest = max(health, key=lambda row: row.get("minutes_since_last_ingest") or 0)
    return stalest


def _base_context(
    request: Request, user: CurrentUser, settings: AppSettings, active_path: str, data: SecurityDataSource
) -> dict:
    return {
        "request": request,
        "user": user,
        "app_title": settings.app_title,
        "demo_mode": settings.demo_mode,
        "nav_items": _nav_items(settings),
        "active_path": active_path,
        "data_as_of": _data_as_of(data),
    }


@router.get("/", response_class=HTMLResponse)
def index(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    # Four independent reads. In live mode each is its own Log Analytics
    # query (a network round trip); running them concurrently instead of
    # sequentially keeps this page's latency to ~1 round trip instead of 4.
    # Cheap and safe in demo mode too (in-process fixture reads). Each is
    # wrapped in _safe_panel so one query failing renders that panel's empty
    # state instead of taking the whole page down (see error.html for the
    # page-level fallback when something outside these four also fails).
    with ThreadPoolExecutor(max_workers=4) as executor:
        compliance_future = executor.submit(_safe_panel, "compliance_trend", lambda: data.compliance_trend(days=14), [])
        severity_mix_future = executor.submit(_safe_panel, "alert_severity_mix", data.alert_severity_mix, [])
        stale_future = executor.submit(_safe_panel, "stale_devices", data.stale_devices, [])
        score_trend_future = executor.submit(_safe_panel, "secure_score_trend", lambda: data.secure_score_trend(days=30), [])

        compliance = compliance_future.result()
        severity_mix = severity_mix_future.result()
        stale = stale_future.result()
        score_trend = score_trend_future.result()

    latest_compliance_pct = compliance[-1]["compliance_percentage"] if compliance else None
    latest_score_pct = score_trend[-1]["percentage_score"] if score_trend else None
    high_severity_open = next(
        (row["open_alerts"] for row in severity_mix if row["severity"] == "high"), 0
    )

    context = _base_context(request, user, settings, "/", data)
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
    rows = _safe_panel("compliance_trend", lambda: data.compliance_trend(days=14), [])
    context = _base_context(request, user, settings, "/compliance", data)
    context["rows"] = rows
    return templates.TemplateResponse(request, "compliance.html", context)


@router.get("/asr", response_class=HTMLResponse)
def asr_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    rows = _safe_panel(
        "asr_hits_by_rule",
        lambda: sorted(data.asr_hits_by_rule(), key=lambda r: r["current_hits"], reverse=True)[:10],
        [],
    )
    context = _base_context(request, user, settings, "/asr", data)
    context["rows"] = rows
    return templates.TemplateResponse(request, "asr.html", context)


@router.get("/alerts", response_class=HTMLResponse)
def alerts_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    order = {"high": 0, "medium": 1, "low": 2, "informational": 3}
    rows = _safe_panel(
        "alert_severity_mix",
        lambda: sorted(data.alert_severity_mix(), key=lambda r: order.get(r["severity"], 99)),
        [],
    )
    context = _base_context(request, user, settings, "/alerts", data)
    context["rows"] = rows
    return templates.TemplateResponse(request, "alerts.html", context)


@router.get("/stale-devices", response_class=HTMLResponse)
def stale_devices_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    rows = _safe_panel("stale_devices", data.stale_devices, [])
    context = _base_context(request, user, settings, "/stale-devices", data)
    context["rows"] = rows
    return templates.TemplateResponse(request, "stale_devices.html", context)


@router.get("/ca-failures", response_class=HTMLResponse)
def ca_failures_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    rows = _safe_panel("ca_failure_hotspots", data.ca_failure_hotspots, [])
    context = _base_context(request, user, settings, "/ca-failures", data)
    context["rows"] = rows
    return templates.TemplateResponse(request, "ca_failures.html", context)


@router.get("/automation", response_class=HTMLResponse)
def automation_page(request: Request, data: DataSourceDep, user: CurrentUserDep, settings: SettingsDep):
    # IdentityAutomationAudit_CL (EP-1) may not exist in every environment
    # yet (see kql/README.md). Both fetches are optimistic: on failure we
    # assume the table isn't there and show a dedicated empty-state rather
    # than a 500 or the generic panel-failure state.
    table_unavailable = False

    def _summary():
        nonlocal table_unavailable
        try:
            return data.automation_activity_summary()
        except Exception:
            logger.exception("automation_activity_summary failed — assuming EP-1 audit table is missing")
            table_unavailable = True
            return []

    def _failures():
        try:
            return data.automation_recent_failures()
        except Exception:
            return []

    summary = _summary()
    failures = _failures()
    context = _base_context(request, user, settings, "/automation", data)
    context.update({"summary": summary, "failures": failures, "table_unavailable": table_unavailable})
    return templates.TemplateResponse(request, "automation.html", context)
