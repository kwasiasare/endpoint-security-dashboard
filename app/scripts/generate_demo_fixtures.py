"""One-off generator for the demo-mode fixture JSON files under app/fixtures/.

Not imported by the app at runtime — this is a dev-time tool to (re)produce
deterministic, realistic-looking demo data. Re-run it if the fixture shape
needs to change:

    python scripts/generate_demo_fixtures.py

Uses a fixed random seed so output is reproducible / diff-friendly.
"""
from __future__ import annotations

import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

random.seed(42)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "app" / "fixtures"
NOW = datetime(2026, 7, 27, 9, 0, 0, tzinfo=UTC)


def write(name: str, data) -> None:
    path = FIXTURES_DIR / name
    path.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"wrote {path}")


def gen_compliance_trend():
    rows = []
    total = 420
    base_pct = 78.0
    for i in range(14, -1, -1):
        day = NOW - timedelta(days=i)
        drift = (14 - i) * 0.6  # gentle upward trend as remediation lands
        noise = random.uniform(-1.5, 1.5)
        pct = round(min(96.0, max(60.0, base_pct + drift + noise)), 1)
        compliant = round(total * pct / 100)
        in_grace = random.randint(5, 18)
        other = random.randint(0, 4)
        non_compliant = total - compliant - in_grace - other
        rows.append(
            {
                "time": day.isoformat(),
                "compliant": compliant,
                "non_compliant": max(non_compliant, 0),
                "in_grace_period": in_grace,
                "other": other,
                "total": total,
                "compliance_percentage": pct,
            }
        )
    return rows


def gen_asr_hits_by_rule():
    rules = [
        "Block executable content from email client and webmail",
        "Block Office applications from creating child processes",
        "Block credential stealing from LSASS",
        "Block Office communication apps from creating child processes",
        "Use advanced protection against ransomware",
        "Block JavaScript/VBScript from launching downloaded executable content",
        "Block persistence through WMI event subscription",
    ]
    rows = []
    for rule in rules:
        current = random.randint(2, 140)
        prior = random.randint(2, 140)
        pct_change = round(100.0 * (current - prior) / prior, 1) if prior else None
        rows.append(
            {"rule_name": rule, "current_hits": current, "prior_hits": prior, "percent_change": pct_change}
        )
    rows.sort(key=lambda r: r["current_hits"], reverse=True)
    return rows


def gen_alert_severity_mix():
    data = [
        ("high", 18, 6),
        ("medium", 47, 12),
        ("low", 63, 9),
        ("informational", 22, 1),
    ]
    rows = []
    for severity, total, open_count in data:
        rows.append(
            {
                "severity": severity,
                "total_alerts": total,
                "open_alerts": open_count,
                "open_percentage": round(100.0 * open_count / total, 1),
            }
        )
    return rows


DEVICE_NAMES = [
    "LT-ACCRA-{:03d}", "LT-LDN-{:03d}", "DT-HQ-{:03d}", "LT-REMOTE-{:03d}", "SRV-EDGE-{:03d}",
]
OS_CHOICES = ["Windows", "macOS", "iOS", "Android"]
FIRST_NAMES = ["ama", "kwabena", "efua", "yaw", "abena", "kojo", "akosua", "kwame", "adjoa", "kofi"]


def gen_stale_devices():
    rows = []
    for i in range(11):
        template = random.choice(DEVICE_NAMES)
        device_name = template.format(i + 1)
        owner = f"{random.choice(FIRST_NAMES)}.{random.choice(FIRST_NAMES)}@contoso.com"
        os_name = random.choice(OS_CHOICES)
        days = random.randint(31, 210)
        last_sync = (NOW - timedelta(days=days)).isoformat()
        compliance_state = random.choice(["compliant", "noncompliant", "inGracePeriod"])
        rows.append(
            {
                "device_name": device_name,
                "owner_upn": owner,
                "operating_system": os_name,
                "compliance_state": compliance_state,
                "last_sync": last_sync,
                "days_since_sync": days,
            }
        )
    rows.sort(key=lambda r: r["days_since_sync"], reverse=True)
    return rows


APPS = ["Office 365 Exchange Online", "Azure Portal", "Salesforce", "Workday", "Microsoft Teams", "SharePoint Online"]
LOCATIONS = ["Accra, Greater Accra, GH", "Kumasi, Ashanti, GH", "London, England, GB", "Lagos, Lagos, NG", "Unknown"]
REASONS = [
    "Invalid username or password",
    "Blocked by Conditional Access policy",
    "MFA required but not completed",
    "Account locked due to repeated failures",
    "Legacy authentication blocked",
]


def gen_ca_failure_hotspots():
    rows = []
    for _ in range(9):
        rows.append(
            {
                "app_display_name": random.choice(APPS),
                "location": random.choice(LOCATIONS),
                "failure_count": random.randint(3, 58),
                "top_failure_reason": random.choice(REASONS),
            }
        )
    rows.sort(key=lambda r: r["failure_count"], reverse=True)
    return rows


def gen_secure_score_trend():
    rows = []
    base = 58.0
    for i in range(30, -1, -1):
        day = NOW - timedelta(days=i)
        drift = (30 - i) * 0.35
        noise = random.uniform(-1.0, 1.0)
        pct = round(min(85.0, max(40.0, base + drift + noise)), 1)
        rows.append({"time": day.isoformat(), "percentage_score": pct})
    return rows


ACTION_TYPES = [
    "DisableUserAccount", "RevokeSignInSessions", "RemoveGroupMembership", "ArchiveMailbox", "NotifyManager",
]


def gen_automation_summary():
    rows = []
    for action in ACTION_TYPES:
        total = random.randint(20, 140)
        failed = random.randint(0, max(1, total // 12))
        skipped = random.randint(0, max(1, total // 20))
        succeeded = total - failed - skipped
        rows.append(
            {
                "action_type": action,
                "total_runs": total,
                "succeeded": succeeded,
                "failed": failed,
                "skipped": skipped,
                "success_percentage": round(100.0 * succeeded / total, 1),
            }
        )
    rows.sort(key=lambda r: r["total_runs"], reverse=True)
    return rows


FAILURE_MESSAGES = [
    "Graph API returned 403: insufficient privileges on target mailbox",
    "User object not found (already deleted upstream)",
    "Timeout calling /users/{id}/revokeSignInSessions after 3 retries",
    "Group membership removal blocked: user is the last owner",
    "Manager lookup failed: manager attribute is null",
]


def gen_automation_failures():
    rows = []
    for _ in range(10):
        when = NOW - timedelta(hours=random.randint(1, 320))
        rows.append(
            {
                "time": when.isoformat(),
                "action_type": random.choice(ACTION_TYPES),
                "target_upn": f"{random.choice(FIRST_NAMES)}.{random.choice(FIRST_NAMES)}@contoso.com",
                "detail_message": random.choice(FAILURE_MESSAGES),
            }
        )
    rows.sort(key=lambda r: r["time"], reverse=True)
    return rows


COLLECTOR_TABLES = [
    "SecDeviceCompliance_CL",
    "SecDefenderAlerts_CL",
    "SecSecureScore_CL",
    "SecStaleDevices_CL",
    "SecSignInFailures_CL",
]


def gen_collector_health():
    rows = []
    for table in COLLECTOR_TABLES:
        minutes_ago = random.randint(4, 40)  # all collectors healthy, well under the ~120min alert threshold
        last_ingest = NOW - timedelta(minutes=minutes_ago)
        rows.append(
            {
                "table_name": table,
                "last_ingest": last_ingest.isoformat(),
                "minutes_since_last_ingest": minutes_ago,
            }
        )
    rows.sort(key=lambda r: r["minutes_since_last_ingest"], reverse=True)
    return rows


if __name__ == "__main__":
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    write("compliance_trend.json", gen_compliance_trend())
    write("asr_hits_by_rule.json", gen_asr_hits_by_rule())
    write("alert_severity_mix.json", gen_alert_severity_mix())
    write("stale_devices.json", gen_stale_devices())
    write("ca_failure_hotspots.json", gen_ca_failure_hotspots())
    write("secure_score_trend.json", gen_secure_score_trend())
    write("automation_summary.json", gen_automation_summary())
    write("automation_failures.json", gen_automation_failures())
    write("collector_health.json", gen_collector_health())
