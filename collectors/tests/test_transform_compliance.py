from __future__ import annotations

from datetime import UTC, datetime

from collectors_impl import compliance

FIXED_NOW = datetime(2026, 7, 27, 12, 0, 0, tzinfo=UTC)

RAW_DEVICE = {
    "id": "dev-1",
    "deviceName": "LAPTOP-01",
    "userPrincipalName": "alice@contoso.com",
    "complianceState": "compliant",
    "operatingSystem": "Windows",
    "osVersion": "10.0.22631",
    "manufacturer": "Dell",
    "model": "Latitude 5420",
    "lastSyncDateTime": "2026-07-27T09:00:00Z",
    "isEncrypted": True,
    "managementAgent": "mdm",
    "azureADRegistered": True,
    "jailBroken": "False",
}


def test_transform_maps_all_fields():
    rows = compliance.transform([RAW_DEVICE], now=FIXED_NOW)

    assert len(rows) == 1
    row = rows[0]
    assert row["TimeGenerated"] == FIXED_NOW.isoformat()
    assert row["DeviceId"] == "dev-1"
    assert row["DeviceName"] == "LAPTOP-01"
    assert row["OwnerUPN"] == "alice@contoso.com"
    assert row["ComplianceState"] == "compliant"
    assert row["IsEncrypted"] is True
    assert row["ManagementAgent"] == "mdm"


def test_transform_handles_empty_input():
    assert compliance.transform([], now=FIXED_NOW) == []


def test_transform_defaults_missing_optional_fields():
    minimal = {"id": "dev-2"}

    rows = compliance.transform([minimal], now=FIXED_NOW)

    row = rows[0]
    assert row["DeviceId"] == "dev-2"
    assert row["DeviceName"] is None
    assert row["IsEncrypted"] is False
    assert row["IsAzureADRegistered"] is False


def test_build_request_params_selects_expected_fields():
    params = compliance.build_request_params()

    assert "complianceState" in params["$select"]
    assert params["$top"] == "999"
