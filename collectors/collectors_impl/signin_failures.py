"""Sign-in failures / Conditional Access hotspot collector.

Source: ``GET /auditLogs/signIns`` (Graph v1.0), filtered to non-success
results: ``status/errorCode ne 0``.
Cadence: hourly, incremental via
``createdDateTime ge <watermark>`` with a deliberate lookback overlap
(``CollectorSettings.signin_lookback_hours``, default 26h) since sign-in logs
can lag their timestamp by tenant replication delay.
Dedup: by sign-in ``id`` against the watermark's recent-id cache.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

TABLE_NAME = "SecSignInFailures_CL"
TABLE_STREAM = f"Custom-{TABLE_NAME}"
GRAPH_URL = "/auditLogs/signIns"
GRAPH_SELECT = (
    "id,createdDateTime,userPrincipalName,appDisplayName,status,"
    "conditionalAccessStatus,appliedConditionalAccessPolicies,"
    "ipAddress,location,deviceDetail,clientAppUsed"
)


def build_request_params(watermark_iso: str | None) -> dict[str, str]:
    filter_clause = "status/errorCode ne 0"
    if watermark_iso:
        filter_clause += f" and createdDateTime ge {watermark_iso}"
    return {"$select": GRAPH_SELECT, "$filter": filter_clause, "$top": "500"}


def _location_string(item: dict[str, Any]) -> str | None:
    loc = item.get("location") or {}
    city = loc.get("city")
    state = loc.get("state")
    country = loc.get("countryOrRegion")
    parts = [p for p in (city, state, country) if p]
    return ", ".join(parts) if parts else None


def _applied_ca_policy_names(item: dict[str, Any]) -> str:
    policies = item.get("appliedConditionalAccessPolicies") or []
    names = [p.get("displayName") for p in policies if p.get("displayName")]
    return ",".join(names)


def transform(raw_items: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Map ``signIns`` failure items to ``SecSignInFailures_CL`` rows."""
    now = now or datetime.now(UTC)
    ingested_at = now.isoformat()

    rows = []
    for item in raw_items:
        status = item.get("status") or {}
        device = item.get("deviceDetail") or {}
        rows.append(
            {
                # TimeGenerated is ingestion time, not event time — see
                # defender_alerts.transform for why (same 2-day ingestion
                # horizon backfill problem). CreatedDateTime carries the
                # real sign-in event time queries should filter/window on.
                "TimeGenerated": ingested_at,
                "SignInId": item.get("id"),
                "UserPrincipalName": item.get("userPrincipalName"),
                "AppDisplayName": item.get("appDisplayName"),
                "ErrorCode": status.get("errorCode"),
                "FailureReason": status.get("failureReason"),
                "ConditionalAccessStatus": item.get("conditionalAccessStatus"),
                "CAPolicyNames": _applied_ca_policy_names(item),
                "IPAddress": item.get("ipAddress"),
                "Location": _location_string(item),
                "DeviceOS": device.get("operatingSystem"),
                "ClientAppUsed": item.get("clientAppUsed"),
                "CreatedDateTime": item.get("createdDateTime"),
            }
        )
    return rows


def dedup_id_field() -> str:
    return "SignInId"
