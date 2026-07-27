from __future__ import annotations

from datetime import UTC, datetime

from collectors_impl import signin_failures

FIXED_NOW = datetime(2026, 7, 27, 12, 0, 0, tzinfo=UTC)

RAW_SIGNIN = {
    "id": "signin-1",
    "createdDateTime": "2026-07-27T08:00:00Z",
    "userPrincipalName": "carol@contoso.com",
    "appDisplayName": "Office 365 Exchange Online",
    "status": {"errorCode": 50126, "failureReason": "Invalid username or password"},
    "conditionalAccessStatus": "failure",
    "appliedConditionalAccessPolicies": [
        {"displayName": "Require MFA for all users"},
        {"displayName": "Block legacy auth"},
    ],
    "ipAddress": "203.0.113.5",
    "location": {"city": "Accra", "state": "Greater Accra", "countryOrRegion": "GH"},
    "deviceDetail": {"operatingSystem": "Windows 11"},
    "clientAppUsed": "Browser",
}


def test_transform_maps_core_fields():
    rows = signin_failures.transform([RAW_SIGNIN], now=FIXED_NOW)

    row = rows[0]
    assert row["SignInId"] == "signin-1"
    assert row["UserPrincipalName"] == "carol@contoso.com"
    assert row["ErrorCode"] == 50126
    assert row["FailureReason"] == "Invalid username or password"
    assert row["CAPolicyNames"] == "Require MFA for all users,Block legacy auth"
    assert row["Location"] == "Accra, Greater Accra, GH"
    assert row["DeviceOS"] == "Windows 11"
    # TimeGenerated is ingestion time, not event time — CreatedDateTime
    # carries the actual sign-in timestamp.
    assert row["TimeGenerated"] == FIXED_NOW.isoformat()
    assert row["CreatedDateTime"] == "2026-07-27T08:00:00Z"


def test_transform_handles_missing_location():
    item = dict(RAW_SIGNIN)
    item["location"] = {}

    rows = signin_failures.transform([item], now=FIXED_NOW)

    assert rows[0]["Location"] is None


def test_transform_handles_no_applied_policies():
    item = dict(RAW_SIGNIN)
    item["appliedConditionalAccessPolicies"] = []

    rows = signin_failures.transform([item], now=FIXED_NOW)

    assert rows[0]["CAPolicyNames"] == ""


def test_transform_handles_empty_input():
    assert signin_failures.transform([], now=FIXED_NOW) == []


def test_dedup_id_field_is_signin_id():
    assert signin_failures.dedup_id_field() == "SignInId"


def test_build_request_params_always_filters_non_success():
    params = signin_failures.build_request_params(None)

    assert "status/errorCode ne 0" in params["$filter"]
    assert "createdDateTime" not in params["$filter"]


def test_build_request_params_adds_watermark_clause():
    params = signin_failures.build_request_params("2026-07-26T10:00:00Z")

    assert "createdDateTime ge 2026-07-26T10:00:00Z" in params["$filter"]
    assert "status/errorCode ne 0" in params["$filter"]
