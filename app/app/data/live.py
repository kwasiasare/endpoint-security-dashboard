"""Live Log Analytics-backed implementation of :class:`SecurityDataSource`.

Uses ``azure-monitor-query``'s ``LogsQueryClient`` (imported lazily so the
package stays optional for tests / demo mode) with a managed identity /
``DefaultAzureCredential`` for auth, matching the managed-identity access
policy provisioned in ``infra/modules/logAnalytics.bicep``.

The KQL text below mirrors ``kql/01_compliance_trend.kql`` etc. — kept as
string constants here (rather than read from the sibling ``kql/`` directory
at runtime) because the app is packaged and deployed independently of the
repo's ``kql/`` folder. **Keep both copies in sync**; the canonical,
documented version of each query lives under ``kql/`` and is what a human
runs directly in the Log Analytics portal.

Parsing of the SDK's table response is split out as a pure function
(:func:`rows_from_table`) so it can be unit tested against a fake table
object without any network access or the SDK installed.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Protocol


class _TableColumn(Protocol):
    name: str


class _LogsTable(Protocol):
    columns: list[_TableColumn] | list[str]
    rows: list[list[Any]]


def rows_from_table(table: _LogsTable) -> list[dict[str, Any]]:
    """Convert an ``azure.monitor.query`` ``LogsTable``-like object (or a
    fake with the same shape) into a list of column-name-keyed dicts."""
    column_names = [c.name if hasattr(c, "name") else c for c in table.columns]
    return [dict(zip(column_names, row, strict=True)) for row in table.rows]


_COMPLIANCE_TREND_QUERY = """
SecDeviceCompliance_CL
| where TimeGenerated >= ago({days}d)
| summarize
    Compliant = countif(ComplianceState == "compliant"),
    NonCompliant = countif(ComplianceState == "noncompliant"),
    InGracePeriod = countif(ComplianceState == "inGracePeriod"),
    Other = countif(ComplianceState !in ("compliant", "noncompliant", "inGracePeriod")),
    TotalDevices = count()
    by bin(TimeGenerated, 1h)
| extend CompliancePercentage = round(100.0 * Compliant / TotalDevices, 1)
| order by TimeGenerated asc
"""

_ASR_HITS_QUERY = """
let currentWindow = SecDefenderAlerts_CL
    | where isnotempty(AsrRuleName)
    | where todatetime(CreatedDateTime) >= ago(7d)
    | summarize CurrentHits = count() by AsrRuleName;
let priorWindow = SecDefenderAlerts_CL
    | where isnotempty(AsrRuleName)
    | where todatetime(CreatedDateTime) between (ago(14d) .. ago(7d))
    | summarize PriorHits = count() by AsrRuleName;
currentWindow
| join kind=fullouter priorWindow on AsrRuleName
| project
    AsrRuleName = coalesce(AsrRuleName, AsrRuleName1),
    CurrentHits = coalesce(CurrentHits, 0),
    PriorHits = coalesce(PriorHits, 0)
| extend PercentChange = iif(PriorHits == 0, real(null), round(100.0 * (CurrentHits - PriorHits) / PriorHits, 1))
| order by CurrentHits desc
"""

_ALERT_SEVERITY_MIX_QUERY = """
SecDefenderAlerts_CL
| where todatetime(CreatedDateTime) >= ago(30d)
| summarize
    TotalAlerts = count(),
    OpenAlerts = countif(Status in ("new", "inProgress"))
    by Severity
| extend OpenPercentage = round(100.0 * OpenAlerts / TotalAlerts, 1)
| order by
    case(Severity == "high", 0, Severity == "medium", 1, Severity == "low", 2, Severity == "informational", 3, 4) asc
"""

_STALE_DEVICES_QUERY = """
SecStaleDevices_CL
| where TimeGenerated == toscalar(SecStaleDevices_CL | where TimeGenerated >= ago(2d) | summarize max(TimeGenerated))
| project DeviceName, OwnerUPN, OperatingSystem, ComplianceState, LastSyncDateTime, DaysSinceSync
| order by DaysSinceSync desc
"""

_CA_FAILURE_HOTSPOTS_QUERY = """
SecSignInFailures_CL
| where todatetime(CreatedDateTime) >= ago(24h)
| summarize c = count() by AppDisplayName, Location = coalesce(Location, "Unknown"), FailureReason
| summarize FailureCount = sum(c), arg_max(c, FailureReason) by AppDisplayName, Location
| project AppDisplayName, Location, FailureCount, TopFailureReason = FailureReason
| order by FailureCount desc
| take 25
"""

_SECURE_SCORE_TREND_QUERY = """
SecSecureScore_CL
| where RecordType == "Summary"
| where TimeGenerated >= ago({days}d)
| summarize PercentageScore = avg(PercentageScore) by bin(TimeGenerated, 1h)
| order by TimeGenerated asc
"""

_AUTOMATION_SUMMARY_QUERY = """
IdentityAutomationAudit_CL
| where TimeGenerated >= ago(7d)
| summarize
    TotalRuns = count(),
    Succeeded = countif(Outcome == "Success"),
    Failed = countif(Outcome == "Failure"),
    Skipped = countif(Outcome == "Skipped")
    by ActionType
| extend SuccessPercentage = round(100.0 * Succeeded / TotalRuns, 1)
| order by TotalRuns desc
"""

_AUTOMATION_FAILURES_QUERY = """
IdentityAutomationAudit_CL
| where TimeGenerated >= ago(14d)
| where Outcome == "Failure"
| project TimeGenerated, ActionType, TargetUPN, DetailMessage
| order by TimeGenerated desc
| take 25
"""

_COLLECTOR_HEALTH_QUERY = """
union isfuzzy=true
    (SecDeviceCompliance_CL | summarize LastIngest = max(TimeGenerated) | extend TableName = "SecDeviceCompliance_CL"),
    (SecDefenderAlerts_CL | summarize LastIngest = max(TimeGenerated) | extend TableName = "SecDefenderAlerts_CL"),
    (SecSecureScore_CL | summarize LastIngest = max(TimeGenerated) | extend TableName = "SecSecureScore_CL"),
    (SecStaleDevices_CL | summarize LastIngest = max(TimeGenerated) | extend TableName = "SecStaleDevices_CL"),
    (SecSignInFailures_CL | summarize LastIngest = max(TimeGenerated) | extend TableName = "SecSignInFailures_CL")
| extend MinutesSinceLastIngest = datetime_diff('minute', now(), LastIngest)
| project TableName, LastIngest, MinutesSinceLastIngest
| order by MinutesSinceLastIngest desc
"""


class LogAnalyticsDataSource:
    def __init__(self, workspace_id: str, credential=None):
        self._workspace_id = workspace_id
        self._credential = credential
        self._client = None  # lazily constructed

    def _get_client(self):
        if self._client is None:
            from azure.identity import DefaultAzureCredential
            from azure.monitor.query import LogsQueryClient

            credential = self._credential or DefaultAzureCredential()
            self._client = LogsQueryClient(credential)
        return self._client

    def _query(self, kql: str, timespan: timedelta | None = None) -> list[dict[str, Any]]:
        from azure.monitor.query import LogsQueryStatus

        client = self._get_client()
        response = client.query_workspace(self._workspace_id, kql, timespan=timespan)
        if response.status != LogsQueryStatus.SUCCESS:
            raise RuntimeError(f"Log Analytics query failed: {getattr(response, 'partial_error', response)}")
        table = response.tables[0]
        return rows_from_table(table)

    def compliance_trend(self, days: int = 14) -> list[dict[str, Any]]:
        rows = self._query(_COMPLIANCE_TREND_QUERY.format(days=days))
        return [
            {
                "time": r["TimeGenerated"],
                "compliant": r["Compliant"],
                "non_compliant": r["NonCompliant"],
                "in_grace_period": r["InGracePeriod"],
                "other": r["Other"],
                "total": r["TotalDevices"],
                "compliance_percentage": r["CompliancePercentage"],
            }
            for r in rows
        ]

    def asr_hits_by_rule(self) -> list[dict[str, Any]]:
        rows = self._query(_ASR_HITS_QUERY)
        return [
            {
                "rule_name": r["AsrRuleName"],
                "current_hits": r["CurrentHits"],
                "prior_hits": r["PriorHits"],
                "percent_change": r["PercentChange"],
            }
            for r in rows
        ]

    def alert_severity_mix(self) -> list[dict[str, Any]]:
        rows = self._query(_ALERT_SEVERITY_MIX_QUERY)
        return [
            {
                "severity": r["Severity"],
                "total_alerts": r["TotalAlerts"],
                "open_alerts": r["OpenAlerts"],
                "open_percentage": r["OpenPercentage"],
            }
            for r in rows
        ]

    def stale_devices(self) -> list[dict[str, Any]]:
        rows = self._query(_STALE_DEVICES_QUERY)
        return [
            {
                "device_name": r["DeviceName"],
                "owner_upn": r["OwnerUPN"],
                "operating_system": r["OperatingSystem"],
                "compliance_state": r["ComplianceState"],
                "last_sync": r["LastSyncDateTime"],
                "days_since_sync": r["DaysSinceSync"],
            }
            for r in rows
        ]

    def ca_failure_hotspots(self) -> list[dict[str, Any]]:
        rows = self._query(_CA_FAILURE_HOTSPOTS_QUERY)
        return [
            {
                "app_display_name": r["AppDisplayName"],
                "location": r["Location"],
                "failure_count": r["FailureCount"],
                "top_failure_reason": r["TopFailureReason"],
            }
            for r in rows
        ]

    def secure_score_trend(self, days: int = 30) -> list[dict[str, Any]]:
        rows = self._query(_SECURE_SCORE_TREND_QUERY.format(days=days))
        return [{"time": r["TimeGenerated"], "percentage_score": r["PercentageScore"]} for r in rows]

    def automation_activity_summary(self) -> list[dict[str, Any]]:
        rows = self._query(_AUTOMATION_SUMMARY_QUERY)
        return [
            {
                "action_type": r["ActionType"],
                "total_runs": r["TotalRuns"],
                "succeeded": r["Succeeded"],
                "failed": r["Failed"],
                "skipped": r["Skipped"],
                "success_percentage": r["SuccessPercentage"],
            }
            for r in rows
        ]

    def automation_recent_failures(self) -> list[dict[str, Any]]:
        rows = self._query(_AUTOMATION_FAILURES_QUERY)
        return [
            {
                "time": r["TimeGenerated"],
                "action_type": r["ActionType"],
                "target_upn": r["TargetUPN"],
                "detail_message": r["DetailMessage"],
            }
            for r in rows
        ]

    def collector_health(self) -> list[dict[str, Any]]:
        rows = self._query(_COLLECTOR_HEALTH_QUERY)
        return [
            {
                "table_name": r["TableName"],
                "last_ingest": r["LastIngest"],
                "minutes_since_last_ingest": r["MinutesSinceLastIngest"],
            }
            for r in rows
        ]
