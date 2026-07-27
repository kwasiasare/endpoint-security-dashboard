from __future__ import annotations

from datetime import UTC, datetime

from collectors_impl import stale_devices

FIXED_NOW = datetime(2026, 7, 27, 12, 0, 0, tzinfo=UTC)


def _device(days_ago: int, **overrides) -> dict:
    from datetime import timedelta

    last_sync = (FIXED_NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = {
        "id": f"dev-{days_ago}",
        "deviceName": f"DEV-{days_ago}",
        "userPrincipalName": "user@contoso.com",
        "lastSyncDateTime": last_sync,
        "operatingSystem": "Windows",
        "complianceState": "compliant",
    }
    base.update(overrides)
    return base


def test_transform_excludes_recently_synced_devices():
    rows = stale_devices.transform([_device(5)], now=FIXED_NOW, threshold_days=30)

    assert rows == []


def test_transform_includes_devices_past_threshold():
    rows = stale_devices.transform([_device(45)], now=FIXED_NOW, threshold_days=30)

    assert len(rows) == 1
    assert rows[0]["DaysSinceSync"] == 45
    assert rows[0]["DeviceId"] == "dev-45"


def test_transform_boundary_at_exact_threshold_is_included():
    rows = stale_devices.transform([_device(30)], now=FIXED_NOW, threshold_days=30)

    assert len(rows) == 1


def test_transform_skips_devices_with_no_last_sync():
    device = _device(45)
    device["lastSyncDateTime"] = None

    rows = stale_devices.transform([device], now=FIXED_NOW, threshold_days=30)

    assert rows == []


def test_transform_skips_devices_with_unparseable_last_sync():
    device = _device(45)
    device["lastSyncDateTime"] = "not-a-date"

    rows = stale_devices.transform([device], now=FIXED_NOW, threshold_days=30)

    assert rows == []


def test_transform_handles_empty_input():
    assert stale_devices.transform([], now=FIXED_NOW) == []


def test_transform_default_threshold_is_30_days():
    rows_29 = stale_devices.transform([_device(29)], now=FIXED_NOW)
    rows_31 = stale_devices.transform([_device(31)], now=FIXED_NOW)

    assert rows_29 == []
    assert len(rows_31) == 1
