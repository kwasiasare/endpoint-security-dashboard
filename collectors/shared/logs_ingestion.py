"""Wrapper around the Azure Monitor Logs Ingestion API.

Sends batches of JSON records to a Log Analytics custom table through a Data
Collection Endpoint (DCE) + Data Collection Rule (DCR), as provisioned in
``infra/modules/logAnalytics.bicep``.

The real Azure SDK client (``azure-monitor-ingestion``) is imported lazily so
this module — and, more importantly, its retry/batching/dedup *logic* — can
be unit tested with a fake uploader and no network access or dependency
installed.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from typing import Any, Protocol

logger = logging.getLogger("collectors.logs_ingestion")


class LogsUploader(Protocol):
    """The subset of ``LogsIngestionClient.upload`` behaviour we depend on."""

    def upload(self, rule_id: str, stream_name: str, logs: list[dict[str, Any]]) -> None: ...


class TransientUploadError(RuntimeError):
    """Raised by a :class:`LogsUploader` implementation for retryable failures
    (429/5xx). Non-retryable failures should raise anything else, which
    :class:`LogsIngestionWriter` will not retry."""


class LogsIngestionWriter:
    """Batches and retries writes of collector records into a Log Analytics
    custom table via the Logs Ingestion API.

    Parameters
    ----------
    uploader:
        Object exposing ``upload(rule_id, stream_name, logs)``. In
        production this is an ``azure.monitor.ingestion.LogsIngestionClient``
        wrapped to match the protocol; in tests it's a simple fake that
        records calls / raises on demand.
    dcr_immutable_id:
        The Data Collection Rule's immutable ID (``dcr-...``).
    batch_size:
        Max records per upload call. The Logs Ingestion API caps request
        size at 1MB; batching also keeps failures cheap to retry.
    """

    def __init__(
        self,
        uploader: LogsUploader,
        dcr_immutable_id: str,
        batch_size: int = 500,
        max_retries: int = 4,
        retry_backoff_seconds: float = 1.5,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self._uploader = uploader
        self._dcr_immutable_id = dcr_immutable_id
        self._batch_size = max(1, batch_size)
        self._max_retries = max_retries
        self._backoff = retry_backoff_seconds
        self._sleep = sleep_fn

    @staticmethod
    def _batches(records: list[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
        for i in range(0, len(records), size):
            yield records[i : i + size]

    def write(
        self,
        stream_name: str,
        records: list[dict[str, Any]],
        on_batch_written: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> int:
        """Upload ``records`` to the given DCR stream (e.g.
        ``Custom-SecDeviceCompliance_CL``). Returns the count written.

        Empty input is a no-op (no upload calls, no retries) — collectors
        should always be safe to run even when a Graph pull returns nothing
        new.

        ``on_batch_written``, if given, is invoked with each batch
        immediately after it uploads successfully — before the next batch is
        attempted. This lets a caller persist incremental progress (e.g. a
        watermark's deduped id cache) per batch, so a failure partway through
        a large write doesn't lose track of what was already durably
        ingested. If a later batch's upload ultimately fails, the exception
        still propagates (re-raised) after any batches that already
        succeeded have been reported via the callback.
        """
        if not records:
            logger.info("No records to write for stream %s; skipping upload", stream_name)
            return 0

        written = 0
        for batch in self._batches(records, self._batch_size):
            self._upload_with_retry(stream_name, batch)
            written += len(batch)
            if on_batch_written is not None:
                on_batch_written(batch)
        logger.info("Wrote %s records to %s", written, stream_name)
        return written

    def _upload_with_retry(self, stream_name: str, batch: list[dict[str, Any]]) -> None:
        attempt = 0
        while True:
            attempt += 1
            try:
                self._uploader.upload(
                    rule_id=self._dcr_immutable_id, stream_name=stream_name, logs=batch
                )
                return
            except TransientUploadError as exc:
                if attempt > self._max_retries:
                    logger.error(
                        "Giving up uploading batch of %s to %s after %s attempts: %s",
                        len(batch), stream_name, attempt, exc,
                    )
                    raise
                delay = self._backoff * (2 ** (attempt - 1))
                logger.warning(
                    "Transient failure uploading to %s (attempt %s/%s): %s; retrying in %.1fs",
                    stream_name, attempt, self._max_retries, exc, delay,
                )
                self._sleep(delay)


class AzureMonitorLogsUploader:
    """Adapts ``azure.monitor.ingestion.LogsIngestionClient`` to the
    :class:`LogsUploader` protocol, translating retryable HTTP failures into
    :class:`TransientUploadError`.
    """

    def __init__(self, endpoint: str, credential):
        from azure.monitor.ingestion import LogsIngestionClient  # local import

        self._client = LogsIngestionClient(endpoint=endpoint, credential=credential)

    def upload(self, rule_id: str, stream_name: str, logs: list[dict[str, Any]]) -> None:
        from azure.core.exceptions import HttpResponseError  # local import

        try:
            self._client.upload(rule_id=rule_id, stream_name=stream_name, logs=logs)
        except HttpResponseError as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code in (429, 500, 502, 503, 504):
                raise TransientUploadError(str(exc)) from exc
            raise
