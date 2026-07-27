"""Watermark + dedup tracking for collectors.

Two concerns are handled here:

1. **Watermark** — the ISO-8601 timestamp of the last successful run for a
   given collector, used to build incremental Graph filters (e.g.
   ``signInDateTime ge <watermark>``) and to avoid re-processing on retries
   that land inside the same trigger window.
2. **Dedup** — a bounded ring of recently-ingested record IDs, used for
   event-style feeds (alerts, sign-ins) where the same record can appear in
   two overlapping pulls because of the deliberate lookback overlap.

Storage is abstracted behind :class:`WatermarkStore` so collectors and unit
tests never depend on Azure Blob Storage directly. :class:`BlobWatermarkStore`
is the production implementation; :class:`InMemoryWatermarkStore` is used in
tests and can double as a local-dev fallback.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

logger = logging.getLogger("collectors.watermark")


@dataclass
class Watermark:
    """State persisted between collector runs."""

    last_run_utc: str | None = None
    recent_ids: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps({"last_run_utc": self.last_run_utc, "recent_ids": self.recent_ids})

    @classmethod
    def from_json(cls, raw: str | None) -> Watermark:
        if not raw:
            return cls()
        data = json.loads(raw)
        return cls(
            last_run_utc=data.get("last_run_utc"),
            recent_ids=list(data.get("recent_ids", [])),
        )


class WatermarkStore(Protocol):
    def load(self, collector_name: str) -> Watermark: ...

    def save(self, collector_name: str, watermark: Watermark) -> None: ...


class InMemoryWatermarkStore:
    """Process-local store. Used in unit tests and as a local-dev fallback
    when no storage connection string is configured (state is lost on
    restart, which is acceptable outside of Azure)."""

    def __init__(self):
        self._data: dict[str, Watermark] = {}

    def load(self, collector_name: str) -> Watermark:
        return self._data.get(collector_name, Watermark())

    def save(self, collector_name: str, watermark: Watermark) -> None:
        self._data[collector_name] = watermark


class BlobWatermarkStore:
    """Persists one JSON blob per collector in a dedicated container.

    Imports ``azure-storage-blob`` lazily so it stays an optional dependency
    for anything that only needs :class:`InMemoryWatermarkStore`.
    """

    def __init__(self, connection_string: str, container_name: str = "collector-watermarks"):
        from azure.storage.blob import BlobServiceClient  # local import

        self._service = BlobServiceClient.from_connection_string(connection_string)
        self._container_name = container_name
        self._ensure_container()

    def _ensure_container(self) -> None:
        container = self._service.get_container_client(self._container_name)
        if not container.exists():
            container.create_container()

    def _blob_name(self, collector_name: str) -> str:
        return f"{collector_name}.watermark.json"

    def load(self, collector_name: str) -> Watermark:
        client = self._service.get_blob_client(self._container_name, self._blob_name(collector_name))
        if not client.exists():
            return Watermark()
        raw = client.download_blob().readall().decode("utf-8")
        return Watermark.from_json(raw)

    def save(self, collector_name: str, watermark: Watermark) -> None:
        client = self._service.get_blob_client(self._container_name, self._blob_name(collector_name))
        client.upload_blob(watermark.to_json(), overwrite=True)


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def odata_datetime(dt: datetime) -> str:
    """Format ``dt`` as an OData filter value: UTC, second precision, 'Z'
    suffix — the form Graph's ``$filter`` documentation uses, rather than
    Python's default microsecond + ``+00:00`` ISO rendering."""
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def effective_filter_watermark(watermark_iso: str | None, lookback_hours: int) -> str | None:
    """Subtract ``lookback_hours`` from a persisted watermark to build an
    OData filter lower bound with deliberate overlap into the previous run's
    window (tolerates tenant replication / read-after-write lag on event
    feeds like alerts and sign-ins). Returns ``None`` unchanged when there's
    no watermark yet (first run pulls everything available)."""
    if not watermark_iso:
        return None
    dt = datetime.fromisoformat(watermark_iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return odata_datetime(dt - timedelta(hours=lookback_hours))


def dedupe_by_id(
    records: list[dict],
    id_field: str,
    already_seen: list[str],
    max_cache_size: int = 2000,
) -> tuple[list[dict], list[str]]:
    """Filter out records whose ``id_field`` value is in ``already_seen``.

    Returns ``(new_records, updated_seen_ids)``. The returned seen-id list is
    capped to ``max_cache_size`` most-recent entries (FIFO) to keep the
    watermark blob small. Records with a missing/``None`` id can't be
    deduped or safely tracked in ``recent_ids`` (they'd all collapse to the
    literal string ``"None"`` and falsely dedupe against each other) — they
    are dropped with a warning rather than silently merged.
    """
    seen_set = set(already_seen)
    new_records = []
    fresh_ids: list[str] = []
    for record in records:
        raw_id = record.get(id_field)
        if raw_id is None:
            logger.warning("Skipping record with missing %r id field: %r", id_field, record)
            continue
        record_id = str(raw_id)
        if record_id in seen_set:
            continue
        new_records.append(record)
        fresh_ids.append(record_id)

    updated = list(already_seen) + fresh_ids
    if len(updated) > max_cache_size:
        updated = updated[-max_cache_size:]
    return new_records, updated
