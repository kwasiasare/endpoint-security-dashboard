"""The data access contract every dashboard view is built against.

Row shapes are documented per method as plain ``dict`` (rather than
Pydantic models) because they are consumed directly by Jinja templates via
``|tojson`` for Chart.js and as plain iterables for HTML tables — a thin
contract keeps both backends (``live.py``, ``demo.py``) simple to keep in
sync. Field names below are the source of truth; both implementations are
unit tested against them.
"""
from __future__ import annotations

from typing import Any, Protocol


class SecurityDataSource(Protocol):
    def compliance_trend(self, days: int = 14) -> list[dict[str, Any]]:
        """Rows: time (ISO str), compliant, non_compliant, in_grace_period,
        other, total, compliance_percentage."""
        ...

    def asr_hits_by_rule(self) -> list[dict[str, Any]]:
        """Rows: rule_name, current_hits, prior_hits, percent_change (float|None)."""
        ...

    def alert_severity_mix(self) -> list[dict[str, Any]]:
        """Rows: severity, total_alerts, open_alerts, open_percentage."""
        ...

    def stale_devices(self) -> list[dict[str, Any]]:
        """Rows: device_name, owner_upn, operating_system, compliance_state,
        last_sync, days_since_sync."""
        ...

    def ca_failure_hotspots(self) -> list[dict[str, Any]]:
        """Rows: app_display_name, location, failure_count, top_failure_reason."""
        ...

    def secure_score_trend(self, days: int = 30) -> list[dict[str, Any]]:
        """Rows: time (ISO str), percentage_score."""
        ...

    def automation_activity_summary(self) -> list[dict[str, Any]]:
        """Rows: action_type, total_runs, succeeded, failed, skipped,
        success_percentage."""
        ...

    def automation_recent_failures(self) -> list[dict[str, Any]]:
        """Rows: time (ISO str), action_type, target_upn, detail_message."""
        ...

    def collector_health(self) -> list[dict[str, Any]]:
        """Rows: table_name, last_ingest (ISO str|None), minutes_since_last_ingest
        (int|None). One row per collector-owned table (kql/12_collector_health.kql);
        a table with no rows yet (e.g. not provisioned) reports last_ingest=None."""
        ...
