"""Unit tests for shared.watermark — dedup logic, watermark JSON round-trip,
and InMemoryWatermarkStore."""
from __future__ import annotations

from datetime import UTC, datetime

from shared.watermark import (
    InMemoryWatermarkStore,
    Watermark,
    dedupe_by_id,
    effective_filter_watermark,
    odata_datetime,
)


def test_watermark_json_round_trip():
    original = Watermark(last_run_utc="2026-07-27T10:00:00+00:00", recent_ids=["a", "b", "c"])

    restored = Watermark.from_json(original.to_json())

    assert restored == original


def test_watermark_from_json_handles_none_and_empty():
    assert Watermark.from_json(None) == Watermark()
    assert Watermark.from_json("") == Watermark()


def test_in_memory_store_returns_empty_watermark_when_absent():
    store = InMemoryWatermarkStore()

    watermark = store.load("compliance")

    assert watermark == Watermark()


def test_in_memory_store_round_trips_save_and_load():
    store = InMemoryWatermarkStore()
    watermark = Watermark(last_run_utc="2026-07-27T10:00:00+00:00", recent_ids=["1"])

    store.save("defender_alerts", watermark)

    assert store.load("defender_alerts") == watermark
    # A different collector name must not see this collector's state.
    assert store.load("signin_failures") == Watermark()


def test_dedupe_by_id_filters_seen_records():
    records = [{"id": "1", "v": "a"}, {"id": "2", "v": "b"}, {"id": "3", "v": "c"}]

    new_records, updated_ids = dedupe_by_id(records, "id", already_seen=["1"])

    assert [r["id"] for r in new_records] == ["2", "3"]
    assert updated_ids == ["1", "2", "3"]


def test_dedupe_by_id_returns_all_when_nothing_seen():
    records = [{"id": "1"}, {"id": "2"}]

    new_records, updated_ids = dedupe_by_id(records, "id", already_seen=[])

    assert len(new_records) == 2
    assert updated_ids == ["1", "2"]


def test_dedupe_by_id_caps_seen_id_cache_size():
    records = [{"id": str(i)} for i in range(10)]

    _, updated_ids = dedupe_by_id(records, "id", already_seen=[], max_cache_size=5)

    assert len(updated_ids) == 5
    assert updated_ids == ["5", "6", "7", "8", "9"]  # keeps most recent


def test_dedupe_by_id_handles_empty_records():
    new_records, updated_ids = dedupe_by_id([], "id", already_seen=["1", "2"])

    assert new_records == []
    assert updated_ids == ["1", "2"]


def test_dedupe_by_id_skips_records_with_missing_id():
    records = [{"id": "1"}, {"other_field": "no id here"}, {"id": None}, {"id": "2"}]

    new_records, updated_ids = dedupe_by_id(records, "id", already_seen=[])

    assert [r.get("id") for r in new_records] == ["1", "2"]
    assert updated_ids == ["1", "2"]


def test_odata_datetime_formats_second_precision_z_suffix():
    dt = datetime(2026, 7, 27, 8, 30, 15, 123456, tzinfo=UTC)

    assert odata_datetime(dt) == "2026-07-27T08:30:15Z"


def test_effective_filter_watermark_subtracts_lookback():
    result = effective_filter_watermark("2026-07-27T10:00:00+00:00", lookback_hours=26)

    assert result == "2026-07-26T08:00:00Z"


def test_effective_filter_watermark_returns_none_when_no_watermark():
    assert effective_filter_watermark(None, lookback_hours=26) is None
