"""Unit tests for shared.logs_ingestion — batching, retry, empty-input no-op."""
from __future__ import annotations

import pytest

from shared.logs_ingestion import LogsIngestionWriter, TransientUploadError


class FakeUploader:
    def __init__(self, fail_times: int = 0):
        self.calls: list[dict] = []
        self._fail_times = fail_times

    def upload(self, rule_id: str, stream_name: str, logs: list[dict]) -> None:
        self.calls.append({"rule_id": rule_id, "stream_name": stream_name, "logs": logs})
        if self._fail_times > 0:
            self._fail_times -= 1
            raise TransientUploadError("simulated throttling")


def _writer(uploader: FakeUploader, sleeps: list[float], **kwargs) -> LogsIngestionWriter:
    return LogsIngestionWriter(
        uploader=uploader,
        dcr_immutable_id="dcr-test",
        sleep_fn=lambda s: sleeps.append(s),
        retry_backoff_seconds=0.01,
        **kwargs,
    )


def test_write_empty_records_is_noop():
    uploader = FakeUploader()
    writer = _writer(uploader, [])

    written = writer.write("Custom-Table_CL", [])

    assert written == 0
    assert uploader.calls == []


def test_write_batches_records():
    uploader = FakeUploader()
    writer = _writer(uploader, [], batch_size=2)

    records = [{"n": i} for i in range(5)]
    written = writer.write("Custom-Table_CL", records)

    assert written == 5
    assert len(uploader.calls) == 3  # 2 + 2 + 1
    assert [len(c["logs"]) for c in uploader.calls] == [2, 2, 1]
    assert all(c["stream_name"] == "Custom-Table_CL" for c in uploader.calls)
    assert all(c["rule_id"] == "dcr-test" for c in uploader.calls)


def test_write_retries_transient_failure_then_succeeds():
    uploader = FakeUploader(fail_times=2)
    sleeps: list[float] = []
    writer = _writer(uploader, sleeps, max_retries=3)

    written = writer.write("Custom-Table_CL", [{"n": 1}])

    assert written == 1
    assert len(uploader.calls) == 3  # 2 failures + 1 success
    assert len(sleeps) == 2


def test_write_gives_up_after_max_retries():
    uploader = FakeUploader(fail_times=10)
    sleeps: list[float] = []
    writer = _writer(uploader, sleeps, max_retries=2)

    with pytest.raises(TransientUploadError):
        writer.write("Custom-Table_CL", [{"n": 1}])

    assert len(uploader.calls) == 3  # initial + 2 retries


def test_write_invokes_on_batch_written_after_each_successful_batch():
    uploader = FakeUploader()
    writer = _writer(uploader, [], batch_size=2)
    seen_batches: list[list[dict]] = []

    records = [{"n": i} for i in range(5)]
    writer.write("Custom-Table_CL", records, on_batch_written=seen_batches.append)

    assert seen_batches == [[{"n": 0}, {"n": 1}], [{"n": 2}, {"n": 3}], [{"n": 4}]]


class _FailsOnSecondBatchUploader:
    """First upload call succeeds; every call after that fails permanently."""

    def __init__(self):
        self.calls: list[dict] = []

    def upload(self, rule_id: str, stream_name: str, logs: list[dict]) -> None:
        self.calls.append({"rule_id": rule_id, "stream_name": stream_name, "logs": logs})
        if len(self.calls) > 1:
            raise TransientUploadError("simulated permanent failure")


def test_write_on_batch_written_only_fires_for_batches_written_before_failure():
    # Batch size 1: first batch (n=0) succeeds, second batch (n=1) fails
    # permanently. on_batch_written must fire for the first batch only —
    # the caller relies on this to persist partial progress before the
    # exception propagates.
    uploader = _FailsOnSecondBatchUploader()
    writer = _writer(uploader, [], batch_size=1, max_retries=0)
    seen_batches: list[list[dict]] = []

    with pytest.raises(TransientUploadError):
        writer.write("Custom-Table_CL", [{"n": 0}, {"n": 1}], on_batch_written=seen_batches.append)

    assert seen_batches == [[{"n": 0}]]
