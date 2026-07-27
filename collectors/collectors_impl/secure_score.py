"""Microsoft Secure Score collector.

Source: ``GET /security/secureScores`` (Graph v1.0), most recent item
(the endpoint returns a history ordered by ``createdDateTime desc``).
Cadence: hourly (secure score itself typically updates less often, but a
cheap, idempotent-looking snapshot every hour keeps the trend chart smooth
and costs one Graph call).
Dedup: none needed beyond Graph's own ``createdDateTime`` — we only take the
single latest item per run, so re-running mid-hour just re-writes the same
snapshot timestamp with (at most) refreshed control scores, which is
acceptable for a trend/gauge view.

One row is written per control (``RecordType = 'Control'``) plus one summary
row (``RecordType = 'Summary'``) per collection run, so KQL can query either
the overall trend or a per-control breakdown from the same table.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

TABLE_NAME = "SecSecureScore_CL"
TABLE_STREAM = f"Custom-{TABLE_NAME}"
GRAPH_URL = "/security/secureScores"
GRAPH_PARAMS = {"$top": "1", "$orderby": "createdDateTime desc"}


def build_request_params() -> dict[str, str]:
    return dict(GRAPH_PARAMS)


def transform(raw_items: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Map the latest ``secureScores`` item to summary + per-control rows."""
    now = now or datetime.now(UTC)
    time_generated = now.isoformat()

    if not raw_items:
        return []

    latest = raw_items[0]
    current_score = latest.get("currentScore")
    max_score = latest.get("maxScore")
    pct = (current_score / max_score * 100) if current_score is not None and max_score else None

    rows: list[dict[str, Any]] = [
        {
            "TimeGenerated": time_generated,
            "RecordType": "Summary",
            "CurrentScore": current_score,
            "MaxScore": max_score,
            "PercentageScore": round(pct, 2) if pct is not None else None,
            "ControlName": None,
            "ControlCategory": None,
            "ControlScore": None,
            "ControlMaxScore": None,
            "ImplementationStatus": None,
        }
    ]

    for control in latest.get("controlScores", []) or []:
        rows.append(
            {
                "TimeGenerated": time_generated,
                "RecordType": "Control",
                "CurrentScore": current_score,
                "MaxScore": max_score,
                "PercentageScore": round(pct, 2) if pct is not None else None,
                "ControlName": control.get("controlName"),
                "ControlCategory": control.get("controlCategory"),
                "ControlScore": control.get("score"),
                "ControlMaxScore": control.get("maxScore") if "maxScore" in control else None,
                "ImplementationStatus": control.get("implementationStatus") or control.get("description"),
            }
        )
    return rows
