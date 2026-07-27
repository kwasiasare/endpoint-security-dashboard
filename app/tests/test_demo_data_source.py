"""Unit tests for app.data.demo.DemoDataSource — fixture loading and shape."""
from __future__ import annotations

from app.data.demo import DemoDataSource

REQUIRED_KEYS = {
    "compliance_trend": {"time", "compliant", "non_compliant", "in_grace_period", "other", "total", "compliance_percentage"},
    "asr_hits_by_rule": {"rule_name", "current_hits", "prior_hits", "percent_change"},
    "alert_severity_mix": {"severity", "total_alerts", "open_alerts", "open_percentage"},
    "stale_devices": {"device_name", "owner_upn", "operating_system", "compliance_state", "last_sync", "days_since_sync"},
    "ca_failure_hotspots": {"app_display_name", "location", "failure_count", "top_failure_reason"},
    "secure_score_trend": {"time", "percentage_score"},
    "automation_activity_summary": {"action_type", "total_runs", "succeeded", "failed", "skipped", "success_percentage"},
    "automation_recent_failures": {"time", "action_type", "target_upn", "detail_message"},
    "collector_health": {"table_name", "last_ingest", "minutes_since_last_ingest"},
}


def test_all_methods_return_nonempty_lists():
    source = DemoDataSource()

    for method_name in REQUIRED_KEYS:
        rows = getattr(source, method_name)()
        assert isinstance(rows, list)
        assert len(rows) > 0, f"{method_name} returned no fixture rows"


def test_all_rows_have_required_keys():
    source = DemoDataSource()

    for method_name, required_keys in REQUIRED_KEYS.items():
        rows = getattr(source, method_name)()
        for row in rows:
            assert required_keys.issubset(row.keys()), f"{method_name} row missing keys: {row}"


def test_compliance_trend_percentages_in_range():
    rows = DemoDataSource().compliance_trend()

    for row in rows:
        assert 0 <= row["compliance_percentage"] <= 100


def test_severity_mix_covers_expected_severities():
    rows = DemoDataSource().alert_severity_mix()

    severities = {row["severity"] for row in rows}
    assert severities == {"high", "medium", "low", "informational"}


def test_stale_devices_all_past_threshold():
    rows = DemoDataSource().stale_devices()

    for row in rows:
        assert row["days_since_sync"] >= 30


def test_demo_source_calls_are_cached_and_stable():
    source = DemoDataSource()

    first = source.stale_devices()
    second = source.stale_devices()

    assert first == second
