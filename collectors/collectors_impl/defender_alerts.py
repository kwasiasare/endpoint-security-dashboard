"""Microsoft Defender alerts collector.

Source: ``GET /security/alerts_v2`` (Graph v1.0).
Cadence: hourly, incremental via ``createdDateTime ge <watermark>``.
Dedup: by alert ``id`` against the watermark's recent-id cache, because the
lookback window deliberately overlaps the previous run by
``CollectorSettings.signin_lookback_hours``-equivalent margin to tolerate
Graph read-after-write lag.

ASR (Attack Surface Reduction) rule hits are *not* pulled from a dedicated
endpoint — Microsoft Defender's per-rule ASR telemetry lives in Advanced
Hunting (``DeviceEvents``), which requires a separate API/license track not
assumed to be available in the dev tenant (see README "Design decisions").
Instead, ASR-related detections that surface as security alerts (category
``attackSurfaceReductionRule`` or a title containing "ASR rule") are tagged
with ``AsrRuleName`` here so the dashboard's "ASR hits by rule" view can be
built from this table. This is a documented approximation, not a full ASR
audit feed.
"""
from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("collectors.defender_alerts")

TABLE_NAME = "SecDefenderAlerts_CL"
TABLE_STREAM = f"Custom-{TABLE_NAME}"
GRAPH_URL = "/security/alerts_v2"
GRAPH_SELECT = (
    "id,title,severity,category,status,classification,determination,"
    "createdDateTime,lastUpdateDateTime,threatFamilyName,detectionSource,"
    "mitreTechniques,evidence"
)

_ASR_RULE_PATTERN = re.compile(r"asr rule[:\s]+([\w \-\/\\.]+)", re.IGNORECASE)


def build_request_params(watermark_iso: str | None) -> dict[str, str]:
    params = {"$select": GRAPH_SELECT, "$top": "500", "$orderby": "createdDateTime asc"}
    if watermark_iso:
        params["$filter"] = f"createdDateTime ge {watermark_iso}"
    return params


def _extract_asr_rule(item: dict[str, Any]) -> str | None:
    if str(item.get("category", "")).lower() != "attacksurfacereductionrule":
        return None
    title = item.get("title", "") or ""
    match = _ASR_RULE_PATTERN.search(title)
    if match:
        return match.group(1).strip()
    # Don't fall back to the raw title: an unrecognized title format means
    # Microsoft changed the wording, and grouping by full free-text titles
    # would silently pollute the "ASR hits by rule" view with one noisy
    # bucket per distinct title instead of a real rule name. Surface it as
    # a log line (an observable signal the extraction pattern needs
    # updating) rather than as silent cardinality noise in the table.
    logger.warning("ASR-tagged alert title didn't match the expected pattern: %r", title)
    return None


def _first_device_and_user(item: dict[str, Any]) -> tuple[str | None, str | None]:
    for e in item.get("evidence", []) or []:
        device = e.get("deviceDnsName")
        user = e.get("userPrincipalName") or e.get("userAccount", {}).get("userPrincipalName") \
            if isinstance(e.get("userAccount"), dict) else e.get("userPrincipalName")
        if device or user:
            return device, user
    return None, None


def transform(raw_items: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Map ``alerts_v2`` items to ``SecDefenderAlerts_CL`` rows."""
    now = now or datetime.now(UTC)
    ingested_at = now.isoformat()

    rows = []
    for item in raw_items:
        device_name, user_upn = _first_device_and_user(item)
        mitre = item.get("mitreTechniques") or []
        rows.append(
            {
                "TimeGenerated": item.get("createdDateTime") or ingested_at,
                "AlertId": item.get("id"),
                "Title": item.get("title"),
                "Severity": item.get("severity"),
                "Category": item.get("category"),
                "Status": item.get("status"),
                "Classification": item.get("classification"),
                "Determination": item.get("determination"),
                "CreatedDateTime": item.get("createdDateTime"),
                "LastUpdateDateTime": item.get("lastUpdateDateTime"),
                "ThreatFamilyName": item.get("threatFamilyName"),
                "DetectionSource": item.get("detectionSource"),
                "MitreTechniques": ",".join(mitre) if isinstance(mitre, list) else str(mitre),
                "DeviceName": device_name,
                "UserPrincipalName": user_upn,
                "AsrRuleName": _extract_asr_rule(item),
            }
        )
    return rows


def dedup_id_field() -> str:
    return "AlertId"
