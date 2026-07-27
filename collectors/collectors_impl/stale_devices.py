"""Stale devices collector (derived, not a direct Graph feed).

Source: reuses the same ``/deviceManagement/managedDevices`` pull as the
compliance collector (see ``compliance.py``); the Azure Function wiring
shares one Graph fetch between both collectors to halve API cost, then
applies this module's ``transform`` to flag devices whose ``lastSyncDateTime``
is older than ``CollectorSettings.stale_device_threshold_days`` (default 30).
Dedup: none — full snapshot per run, same rationale as compliance.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

TABLE_NAME = "SecStaleDevices_CL"
TABLE_STREAM = f"Custom-{TABLE_NAME}"


def _parse_graph_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        # Graph returns RFC3339 with a trailing 'Z'.
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def transform(
    raw_items: list[dict[str, Any]],
    now: datetime | None = None,
    threshold_days: int = 30,
) -> list[dict[str, Any]]:
    """Filter ``managedDevices`` items down to stale ones and shape rows."""
    now = now or datetime.now(UTC)
    time_generated = now.isoformat()

    rows = []
    for item in raw_items:
        last_sync = _parse_graph_datetime(item.get("lastSyncDateTime"))
        if last_sync is None:
            continue
        days_since_sync = (now - last_sync).days
        if days_since_sync < threshold_days:
            continue

        rows.append(
            {
                "TimeGenerated": time_generated,
                "DeviceId": item.get("id"),
                "DeviceName": item.get("deviceName"),
                "OwnerUPN": item.get("userPrincipalName"),
                "LastSyncDateTime": item.get("lastSyncDateTime"),
                "DaysSinceSync": days_since_sync,
                "OperatingSystem": item.get("operatingSystem"),
                "ComplianceState": item.get("complianceState"),
            }
        )
    return rows
