"""Azure Functions v2 (Python programming model) app: timer-triggered
security data collectors.

Each function follows the same shape:

1. Acquire a Graph token (app-only, client credentials) via
   ``shared.graph_client.ClientCredentialTokenProvider``.
2. Pull data with retry + pagination via ``shared.graph_client.GraphClient``.
3. Run the pure ``transform`` for that collector (``collectors_impl/*``).
4. Dedup against the watermark store where applicable (event-style feeds).
5. Write rows via ``shared.logs_ingestion.LogsIngestionWriter`` and persist
   the new watermark — the shared tail of every run, factored into
   ``_write_and_mark`` below. The fetch/dedup step deliberately stays inline
   per function rather than behind a generic dispatcher: that's exactly the
   part that differs collector-to-collector (some are full snapshots, some
   are incremental+deduped, one writes two tables from a single Graph pull),
   so generalizing it would just relocate the special-casing.

All four run hourly (``0 0 * * * *``), staggered by a few minutes each to
avoid a thundering herd against Graph and the Logs Ingestion endpoint.
Consumption-plan cold start plus Graph pagination easily fits inside a
10-minute function timeout for a dev-tenant-sized directory; see
``host.json`` for the configured timeout.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime

import azure.functions as func

from collectors_impl import compliance, defender_alerts, secure_score, signin_failures, stale_devices
from shared.config import CollectorSettings, GraphSettings, LogsIngestionSettings, WatermarkSettings
from shared.graph_client import ClientCredentialTokenProvider, GraphClient
from shared.logs_ingestion import AzureMonitorLogsUploader, LogsIngestionWriter
from shared.watermark import (
    BlobWatermarkStore,
    InMemoryWatermarkStore,
    Watermark,
    WatermarkStore,
    dedupe_by_id,
    effective_filter_watermark,
    utcnow_iso,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("collectors")

app = func.FunctionApp()


def _graph_client() -> GraphClient:
    settings = GraphSettings.from_env()
    if not (settings.tenant_id and settings.client_id and settings.client_secret):
        raise RuntimeError(
            "GRAPH_TENANT_ID / GRAPH_CLIENT_ID / GRAPH_CLIENT_SECRET must be set "
            "as Function App settings (see infra/ and README for provisioning)."
        )
    import requests  # local import: keep requests optional for pure-transform tests

    class _RequestsTransport:
        def request(self, method, url, headers=None, params=None, json=None, timeout=None):
            return requests.request(method, url, headers=headers, params=params, json=json, timeout=timeout)

    token_provider = ClientCredentialTokenProvider(
        tenant_id=settings.tenant_id,
        client_id=settings.client_id,
        client_secret=settings.client_secret,
        authority_host=settings.authority_host,
    )
    return GraphClient(
        token_provider=token_provider,
        transport=_RequestsTransport(),
        scope=settings.scope,
        timeout_seconds=settings.request_timeout_seconds,
        max_retries=settings.max_retries,
        retry_backoff_seconds=settings.retry_backoff_seconds,
    )


def _logs_writer() -> LogsIngestionWriter:
    settings = LogsIngestionSettings.from_env()
    if not (settings.dce_endpoint and settings.dcr_immutable_id):
        raise RuntimeError(
            "LOGS_DCE_ENDPOINT / LOGS_DCR_IMMUTABLE_ID must be set as Function App "
            "settings (provisioned by infra/modules/logAnalytics.bicep)."
        )
    from azure.identity import ManagedIdentityCredential

    uploader = AzureMonitorLogsUploader(endpoint=settings.dce_endpoint, credential=ManagedIdentityCredential())
    return LogsIngestionWriter(
        uploader=uploader,
        dcr_immutable_id=settings.dcr_immutable_id,
        batch_size=settings.batch_size,
        max_retries=settings.max_retries,
        retry_backoff_seconds=settings.retry_backoff_seconds,
    )


def _watermark_store() -> WatermarkStore:
    settings = WatermarkSettings.from_env()
    if not settings.storage_connection_string:
        logger.warning("No AzureWebJobsStorage connection string; using in-memory watermark store (dev only).")
        return InMemoryWatermarkStore()
    return BlobWatermarkStore(settings.storage_connection_string, settings.container_name)


def _write_and_mark(
    writer: LogsIngestionWriter,
    store: WatermarkStore,
    collector_name: str,
    table_stream: str,
    rows: list[dict],
    watermark: Watermark,
) -> int:
    """Shared tail of every collector run: write rows, persist the new
    watermark, log the outcome. Takes an already-built ``watermark`` rather
    than constructing one itself, since incremental collectors need to carry
    forward a deduped ``recent_ids`` list and snapshot collectors don't."""
    written = writer.write(table_stream, rows)
    store.save(collector_name, watermark)
    logger.info("%s: wrote %s rows", collector_name, written)
    return written


def _write_incremental_and_mark(
    writer: LogsIngestionWriter,
    store: WatermarkStore,
    collector_name: str,
    table_stream: str,
    rows: list[dict],
    id_field: str,
    prior_watermark: Watermark,
    dedup_cache_size: int,
    completed_last_run_utc: str,
) -> int:
    """Tail for incremental (dedup + watermark) collector runs.

    Persists ``recent_ids`` after each successfully-written batch — rather
    than only once at the very end — so a failure partway through a large
    write still leaves the already-ingested batches marked as seen and
    excluded from the next run's dedup pass (no duplicate re-ingestion on
    retry). ``last_run_utc`` is deliberately held at its *prior* value until
    every batch has written successfully: a filter built from a
    prematurely-advanced watermark would permanently skip a batch that
    failed to write and never gets picked up again.
    """
    seen_ids = list(prior_watermark.recent_ids)

    def _on_batch_written(batch: list[dict]) -> None:
        nonlocal seen_ids
        batch_ids = [str(r.get(id_field)) for r in batch]
        seen_ids = seen_ids + batch_ids
        if len(seen_ids) > dedup_cache_size:
            seen_ids = seen_ids[-dedup_cache_size:]
        store.save(collector_name, Watermark(last_run_utc=prior_watermark.last_run_utc, recent_ids=seen_ids))

    written = writer.write(table_stream, rows, on_batch_written=_on_batch_written)
    store.save(collector_name, Watermark(last_run_utc=completed_last_run_utc, recent_ids=seen_ids))
    logger.info("%s: wrote %s rows", collector_name, written)
    return written


@app.function_name(name="CollectDeviceCompliance")
@app.timer_trigger(schedule="0 0 * * * *", arg_name="timer", run_on_startup=False)
def collect_device_compliance(timer: func.TimerRequest) -> None:
    """Hourly: full snapshot of device compliance state, plus the derived
    stale-device view from the same Graph pull (saves a second API call)."""
    graph = _graph_client()
    settings = GraphSettings.from_env()
    writer = _logs_writer()
    store = _watermark_store()
    now = datetime.now(UTC)

    raw_items = graph.get_all(
        f"{settings.graph_base_url}{compliance.GRAPH_URL}",
        params=compliance.build_request_params(),
    )

    compliance_rows = compliance.transform(raw_items, now=now)
    _write_and_mark(
        writer, store, "compliance", compliance.TABLE_STREAM, compliance_rows, Watermark(last_run_utc=utcnow_iso())
    )

    stale_settings = CollectorSettings.from_env()
    stale_rows = stale_devices.transform(raw_items, now=now, threshold_days=stale_settings.stale_device_threshold_days)
    _write_and_mark(
        writer, store, "stale_devices", stale_devices.TABLE_STREAM, stale_rows, Watermark(last_run_utc=utcnow_iso())
    )


@app.function_name(name="CollectDefenderAlerts")
@app.timer_trigger(schedule="0 5 * * * *", arg_name="timer", run_on_startup=False)
def collect_defender_alerts(timer: func.TimerRequest) -> None:
    """Hourly (offset +5m): incremental Defender alert pull with dedup."""
    graph = _graph_client()
    settings = GraphSettings.from_env()
    collector_settings = CollectorSettings.from_env()
    writer = _logs_writer()
    store = _watermark_store()
    now = datetime.now(UTC)

    watermark = store.load("defender_alerts")
    effective_watermark = effective_filter_watermark(
        watermark.last_run_utc, collector_settings.signin_lookback_hours
    )
    raw_items = graph.get_all(
        f"{settings.graph_base_url}{defender_alerts.GRAPH_URL}",
        params=defender_alerts.build_request_params(effective_watermark),
    )
    rows = defender_alerts.transform(raw_items, now=now)
    new_rows, _ = dedupe_by_id(
        rows, defender_alerts.dedup_id_field(), watermark.recent_ids, collector_settings.dedup_id_cache_size
    )

    _write_incremental_and_mark(
        writer,
        store,
        "defender_alerts",
        defender_alerts.TABLE_STREAM,
        new_rows,
        defender_alerts.dedup_id_field(),
        watermark,
        collector_settings.dedup_id_cache_size,
        utcnow_iso(),
    )


@app.function_name(name="CollectSecureScore")
@app.timer_trigger(schedule="0 10 * * * *", arg_name="timer", run_on_startup=False)
def collect_secure_score(timer: func.TimerRequest) -> None:
    """Hourly (offset +10m): latest Secure Score snapshot."""
    graph = _graph_client()
    settings = GraphSettings.from_env()
    writer = _logs_writer()
    store = _watermark_store()
    now = datetime.now(UTC)

    raw_items = graph.get_all(
        f"{settings.graph_base_url}{secure_score.GRAPH_URL}",
        params=secure_score.build_request_params(),
    )
    rows = secure_score.transform(raw_items, now=now)

    _write_and_mark(
        writer, store, "secure_score", secure_score.TABLE_STREAM, rows, Watermark(last_run_utc=utcnow_iso())
    )


@app.function_name(name="CollectSignInFailures")
@app.timer_trigger(schedule="0 15 * * * *", arg_name="timer", run_on_startup=False)
def collect_signin_failures(timer: func.TimerRequest) -> None:
    """Hourly (offset +15m): incremental sign-in failure pull with dedup."""
    graph = _graph_client()
    settings = GraphSettings.from_env()
    collector_settings = CollectorSettings.from_env()
    writer = _logs_writer()
    store = _watermark_store()
    now = datetime.now(UTC)

    watermark = store.load("signin_failures")
    effective_watermark = effective_filter_watermark(
        watermark.last_run_utc, collector_settings.signin_lookback_hours
    )
    raw_items = graph.get_all(
        f"{settings.graph_base_url}{signin_failures.GRAPH_URL}",
        params=signin_failures.build_request_params(effective_watermark),
    )
    rows = signin_failures.transform(raw_items, now=now)
    new_rows, _ = dedupe_by_id(
        rows, signin_failures.dedup_id_field(), watermark.recent_ids, collector_settings.dedup_id_cache_size
    )

    _write_incremental_and_mark(
        writer,
        store,
        "signin_failures",
        signin_failures.TABLE_STREAM,
        new_rows,
        signin_failures.dedup_id_field(),
        watermark,
        collector_settings.dedup_id_cache_size,
        utcnow_iso(),
    )
