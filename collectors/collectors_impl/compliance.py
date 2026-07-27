"""Device compliance snapshot collector.

Source: ``GET /deviceManagement/managedDevices`` (Graph v1.0).
Cadence: hourly full snapshot (no incremental filter — compliance state can
flip without a corresponding "modified" timestamp we can rely on, so we take
the small cost of a full pull over the risk of missing a state change).
Dedup: none needed — every row is a timestamped snapshot, deliberately not
deduplicated, so the KQL trend query can bucket by ``bin(TimeGenerated, 1h)``.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

TABLE_NAME = "SecDeviceCompliance_CL"
TABLE_STREAM = f"Custom-{TABLE_NAME}"
GRAPH_URL = "/deviceManagement/managedDevices"
GRAPH_SELECT = (
    "id,deviceName,userPrincipalName,complianceState,operatingSystem,osVersion,"
    "manufacturer,model,lastSyncDateTime,isEncrypted,managementAgent,"
    "azureADRegistered,jailBroken"
)


def build_request_params() -> dict[str, str]:
    return {"$select": GRAPH_SELECT, "$top": "999"}


def transform(raw_items: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Map ``managedDevices`` items to ``SecDeviceCompliance_CL`` rows."""
    now = now or datetime.now(UTC)
    time_generated = now.isoformat()

    rows = []
    for item in raw_items:
        rows.append(
            {
                "TimeGenerated": time_generated,
                "DeviceId": item.get("id"),
                "DeviceName": item.get("deviceName"),
                "OwnerUPN": item.get("userPrincipalName"),
                "ComplianceState": item.get("complianceState"),
                "OperatingSystem": item.get("operatingSystem"),
                "OSVersion": item.get("osVersion"),
                "Manufacturer": item.get("manufacturer"),
                "Model": item.get("model"),
                "LastSyncDateTime": item.get("lastSyncDateTime"),
                "IsEncrypted": bool(item.get("isEncrypted", False)),
                "ManagementAgent": item.get("managementAgent"),
                "IsAzureADRegistered": bool(item.get("azureADRegistered", False)),
                "IsJailBroken": item.get("jailBroken", "Unknown"),
            }
        )
    return rows
