from __future__ import annotations

from datetime import UTC, datetime

from collectors_impl import defender_alerts

FIXED_NOW = datetime(2026, 7, 27, 12, 0, 0, tzinfo=UTC)

RAW_ALERT = {
    "id": "alert-1",
    "title": "Malware detected on device",
    "severity": "high",
    "category": "Malware",
    "status": "new",
    "classification": "truePositive",
    "determination": "malware",
    "createdDateTime": "2026-07-27T08:00:00Z",
    "lastUpdateDateTime": "2026-07-27T08:05:00Z",
    "threatFamilyName": "Trojan:Win32/Fakejob",
    "detectionSource": "microsoftDefenderForEndpoint",
    "mitreTechniques": ["T1059", "T1105"],
    "evidence": [
        {"deviceDnsName": "laptop-02.contoso.com", "userPrincipalName": "bob@contoso.com"}
    ],
}

RAW_ASR_ALERT = {
    "id": "alert-2",
    "title": "ASR rule: Block executable content from email client and webmail",
    "severity": "medium",
    "category": "attackSurfaceReductionRule",
    "status": "new",
    "createdDateTime": "2026-07-27T08:10:00Z",
    "evidence": [],
}


def test_transform_maps_core_fields():
    rows = defender_alerts.transform([RAW_ALERT], now=FIXED_NOW)

    row = rows[0]
    assert row["AlertId"] == "alert-1"
    # TimeGenerated is ingestion time, not event time — CreatedDateTime
    # (below) carries the actual alert creation timestamp.
    assert row["TimeGenerated"] == FIXED_NOW.isoformat()
    assert row["CreatedDateTime"] == "2026-07-27T08:00:00Z"
    assert row["Severity"] == "high"
    assert row["MitreTechniques"] == "T1059,T1105"
    assert row["DeviceName"] == "laptop-02.contoso.com"
    assert row["UserPrincipalName"] == "bob@contoso.com"
    assert row["AsrRuleName"] is None


def test_transform_extracts_asr_rule_name():
    rows = defender_alerts.transform([RAW_ASR_ALERT], now=FIXED_NOW)

    row = rows[0]
    assert row["AsrRuleName"] == "Block executable content from email client and webmail"


def test_transform_asr_alert_with_unrecognized_title_falls_back_to_none():
    # An ASR-categorized alert whose title doesn't match the expected
    # "ASR rule: <name>" wording (e.g. Microsoft changes it) must not
    # pollute the by-rule grouping with the raw title — it should come
    # back as None rather than a noisy one-off "rule name".
    item = dict(RAW_ASR_ALERT)
    item["title"] = "Suspicious activity blocked by attack surface reduction"

    rows = defender_alerts.transform([item], now=FIXED_NOW)

    assert rows[0]["AsrRuleName"] is None


def test_transform_time_generated_is_ingest_time_even_without_created_date():
    item = dict(RAW_ALERT)
    item["createdDateTime"] = None

    rows = defender_alerts.transform([item], now=FIXED_NOW)

    assert rows[0]["TimeGenerated"] == FIXED_NOW.isoformat()
    assert rows[0]["CreatedDateTime"] is None


def test_transform_handles_missing_evidence():
    item = dict(RAW_ALERT)
    item.pop("evidence")

    rows = defender_alerts.transform([item], now=FIXED_NOW)

    assert rows[0]["DeviceName"] is None
    assert rows[0]["UserPrincipalName"] is None


def test_first_device_and_user_accumulates_across_separate_evidence_items():
    # Device evidence on one item, user evidence on a different item — both
    # should be picked up, not just whichever the loop reaches first.
    item = dict(RAW_ALERT)
    item["evidence"] = [
        {"deviceDnsName": "laptop-09.contoso.com"},
        {"userPrincipalName": "dana@contoso.com"},
    ]

    rows = defender_alerts.transform([item], now=FIXED_NOW)

    assert rows[0]["DeviceName"] == "laptop-09.contoso.com"
    assert rows[0]["UserPrincipalName"] == "dana@contoso.com"


def test_first_device_and_user_reads_nested_user_account():
    item = dict(RAW_ALERT)
    item["evidence"] = [
        {"deviceDnsName": "laptop-11.contoso.com", "userAccount": {"userPrincipalName": "erin@contoso.com"}},
    ]

    rows = defender_alerts.transform([item], now=FIXED_NOW)

    assert rows[0]["DeviceName"] == "laptop-11.contoso.com"
    assert rows[0]["UserPrincipalName"] == "erin@contoso.com"


def test_dedup_id_field_is_alert_id():
    assert defender_alerts.dedup_id_field() == "AlertId"


def test_build_request_params_includes_watermark_filter():
    params = defender_alerts.build_request_params("2026-07-27T00:00:00Z")

    assert "createdDateTime ge 2026-07-27T00:00:00Z" in params["$filter"]


def test_build_request_params_omits_filter_without_watermark():
    params = defender_alerts.build_request_params(None)

    assert "$filter" not in params
