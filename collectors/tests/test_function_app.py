"""Orchestration tests for function_app.py's shared write/watermark tail
(`_write_and_mark`, `_write_incremental_and_mark`), using the existing
in-memory fakes rather than the Azure Functions runtime or real Graph/Log
Analytics clients.
"""
from __future__ import annotations

import pytest

from function_app import _write_and_mark, _write_incremental_and_mark
from shared.logs_ingestion import LogsIngestionWriter, TransientUploadError
from shared.watermark import InMemoryWatermarkStore, Watermark


class _FailsAfterNCallsUploader:
    def __init__(self, succeed_calls: int):
        self.calls: list[dict] = []
        self._succeed_calls = succeed_calls

    def upload(self, rule_id: str, stream_name: str, logs: list[dict]) -> None:
        self.calls.append({"rule_id": rule_id, "stream_name": stream_name, "logs": logs})
        if len(self.calls) > self._succeed_calls:
            raise TransientUploadError("simulated permanent failure")


def _writer(uploader, batch_size: int = 500) -> LogsIngestionWriter:
    return LogsIngestionWriter(
        uploader=uploader,
        dcr_immutable_id="dcr-test",
        batch_size=batch_size,
        max_retries=0,
        sleep_fn=lambda _s: None,
    )


def test_write_and_mark_writes_rows_and_saves_watermark():
    uploader = _FailsAfterNCallsUploader(succeed_calls=99)
    writer = _writer(uploader)
    store = InMemoryWatermarkStore()
    rows = [{"DeviceId": "1"}, {"DeviceId": "2"}]

    written = _write_and_mark(writer, store, "compliance", "Custom-Table_CL", rows, Watermark(last_run_utc="t1"))

    assert written == 2
    assert store.load("compliance") == Watermark(last_run_utc="t1")


def test_write_incremental_and_mark_advances_watermark_on_full_success():
    uploader = _FailsAfterNCallsUploader(succeed_calls=99)
    writer = _writer(uploader, batch_size=2)
    store = InMemoryWatermarkStore()
    prior = Watermark(last_run_utc="2026-07-27T00:00:00Z", recent_ids=["a"])
    rows = [{"AlertId": "b"}, {"AlertId": "c"}, {"AlertId": "d"}]

    written = _write_incremental_and_mark(
        writer, store, "defender_alerts", "Custom-Table_CL", rows, "AlertId", prior, 2000, "2026-07-27T01:00:00Z"
    )

    assert written == 3
    final = store.load("defender_alerts")
    assert final.last_run_utc == "2026-07-27T01:00:00Z"
    assert final.recent_ids == ["a", "b", "c", "d"]


def test_write_incremental_and_mark_persists_partial_progress_on_batch_failure():
    # batch_size=1: first two batches ("b", "c") succeed, the third ("d")
    # fails permanently. The watermark saved by the on_batch_written
    # callback must reflect the two successful batches, with last_run_utc
    # left at its *prior* value (not advanced to the "completed" value,
    # since the run as a whole did not complete).
    uploader = _FailsAfterNCallsUploader(succeed_calls=2)
    writer = _writer(uploader, batch_size=1)
    store = InMemoryWatermarkStore()
    prior = Watermark(last_run_utc="2026-07-27T00:00:00Z", recent_ids=["a"])
    rows = [{"AlertId": "b"}, {"AlertId": "c"}, {"AlertId": "d"}]

    with pytest.raises(TransientUploadError):
        _write_incremental_and_mark(
            writer, store, "defender_alerts", "Custom-Table_CL", rows, "AlertId", prior, 2000,
            "2026-07-27T01:00:00Z",
        )

    partial = store.load("defender_alerts")
    assert partial.last_run_utc == "2026-07-27T00:00:00Z"  # unchanged — run didn't complete
    assert partial.recent_ids == ["a", "b", "c"]  # only the two written batches added


def test_write_incremental_and_mark_caps_recent_ids_cache_size():
    uploader = _FailsAfterNCallsUploader(succeed_calls=99)
    writer = _writer(uploader, batch_size=1)
    store = InMemoryWatermarkStore()
    prior = Watermark(last_run_utc="t0", recent_ids=["a", "b"])
    rows = [{"AlertId": "c"}, {"AlertId": "d"}]

    _write_incremental_and_mark(writer, store, "defender_alerts", "Custom-Table_CL", rows, "AlertId", prior, 3, "t1")

    final = store.load("defender_alerts")
    assert final.recent_ids == ["b", "c", "d"]  # capped to 3, oldest ("a") dropped
