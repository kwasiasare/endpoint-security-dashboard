"""Guards against the two copies of each KQL query (kql/*.kql, the canonical
human-run version, vs. the string constants in app/app/data/live.py, kept
separate because the app is packaged/deployed independently of kql/) silently
drifting apart. See live.py's module docstring for why the duplication
exists at all.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.data import live

KQL_DIR = Path(__file__).resolve().parents[2] / "kql"

# (kql filename, live.py constant name, .format() kwargs to apply to the
# live.py constant so it matches the .kql file's hardcoded defaults).
QUERY_PAIRS = [
    ("01_compliance_trend.kql", "_COMPLIANCE_TREND_QUERY", {"days": 14}),
    ("02_asr_hits_by_rule.kql", "_ASR_HITS_QUERY", {}),
    ("03_alert_severity_mix.kql", "_ALERT_SEVERITY_MIX_QUERY", {}),
    ("04_stale_devices.kql", "_STALE_DEVICES_QUERY", {}),
    ("05_ca_failure_hotspots.kql", "_CA_FAILURE_HOTSPOTS_QUERY", {}),
    ("06_secure_score_trend.kql", "_SECURE_SCORE_TREND_QUERY", {"days": 30}),
    ("10_automation_activity_summary.kql", "_AUTOMATION_SUMMARY_QUERY", {}),
    ("11_automation_recent_failures.kql", "_AUTOMATION_FAILURES_QUERY", {}),
    ("12_collector_health.kql", "_COLLECTOR_HEALTH_QUERY", {}),
]


def _strip_comment_lines(kql_text: str) -> str:
    """Drop every full-line ``//`` comment (header + any inline explanatory
    lines) and surrounding blank lines, leaving just the executable query."""
    lines = [line for line in kql_text.splitlines() if not line.lstrip().startswith("//")]
    return "\n".join(lines).strip()


@pytest.mark.parametrize("kql_filename,constant_name,format_kwargs", QUERY_PAIRS)
def test_kql_file_matches_live_constant(kql_filename, constant_name, format_kwargs):
    kql_text = (KQL_DIR / kql_filename).read_text(encoding="utf-8")
    expected = _strip_comment_lines(kql_text)

    live_query = getattr(live, constant_name).format(**format_kwargs).strip()

    assert live_query == expected, (
        f"kql/{kql_filename} and live.{constant_name} have drifted apart — "
        "keep both copies of the query in sync (see live.py module docstring)."
    )
