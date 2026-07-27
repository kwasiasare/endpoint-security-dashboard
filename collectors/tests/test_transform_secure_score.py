from __future__ import annotations

from datetime import UTC, datetime

from collectors_impl import secure_score

FIXED_NOW = datetime(2026, 7, 27, 12, 0, 0, tzinfo=UTC)

RAW_SCORE = {
    "id": "score-1",
    "createdDateTime": "2026-07-27T00:00:00Z",
    "currentScore": 65.5,
    "maxScore": 100,
    "controlScores": [
        {
            "controlName": "MFARegistrationV2",
            "controlCategory": "Identity",
            "score": 8,
            "maxScore": 10,
            "implementationStatus": "Enforced",
        },
        {
            "controlName": "AutoDeviceEncryption",
            "controlCategory": "Device",
            "score": 5,
            "maxScore": 5,
        },
    ],
}


def test_transform_produces_summary_and_control_rows():
    rows = secure_score.transform([RAW_SCORE], now=FIXED_NOW)

    assert len(rows) == 3  # 1 summary + 2 controls
    summary = rows[0]
    assert summary["RecordType"] == "Summary"
    assert summary["CurrentScore"] == 65.5
    assert summary["PercentageScore"] == 65.5

    control_rows = rows[1:]
    assert {r["ControlName"] for r in control_rows} == {"MFARegistrationV2", "AutoDeviceEncryption"}
    assert all(r["RecordType"] == "Control" for r in control_rows)


def test_transform_handles_empty_input():
    assert secure_score.transform([], now=FIXED_NOW) == []


def test_transform_handles_missing_control_scores():
    item = {"currentScore": 50, "maxScore": 100}

    rows = secure_score.transform([item], now=FIXED_NOW)

    assert len(rows) == 1
    assert rows[0]["RecordType"] == "Summary"


def test_transform_handles_zero_max_score_without_division_error():
    item = {"currentScore": 0, "maxScore": 0}

    rows = secure_score.transform([item], now=FIXED_NOW)

    assert rows[0]["PercentageScore"] is None


def test_transform_only_uses_first_item():
    rows = secure_score.transform([RAW_SCORE, {"currentScore": 1, "maxScore": 1}], now=FIXED_NOW)

    assert rows[0]["CurrentScore"] == 65.5
