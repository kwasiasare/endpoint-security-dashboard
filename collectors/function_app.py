"""Azure Functions v2 (Python programming model) app: timer-triggered
security data collectors.

Each function follows the same shape:

1. Acquire a Graph token (app-only, client credentials) via
   ``shared.graph_client.ClientCredentialTokenProvider``.
2. Pull data with retry + pagination via ``shared.graph_client.GraphClient``.
3. Run the pure ``transform`` for that collector (``collectors_impl/*``).
4. Dedup against the watermark store where applicable (event-style feeds).
5. Write rows via ``shared.logs_ingestion.LogsIngestionWriter``.
6. Persist the new watermark.

All five run hourly (``0 0 * * * *``), staggered by a few minutes each to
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
from shared.watermark import BlobWatermarkStore, InMemoryWatermarkStore, Watermark, dedupe_by_id, utcnow_iso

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


def _watermark_store():
    settings = WatermarkSettings.from_env()
    if not settings.storage_connection_string:
        logger.warning("No AzureWebJobsStorage connection string; using in-memory watermark store (dev only).")
        return InMemoryWatermarkStore()
    return BlobWatermarkStore(settings.storage_connection_string, settings.container_name)


@app.function_name(name="CollectDeviceCompliance")
@app.timer_trigger(schedule="0 0 * * * *", arg_name="timer", run_on_startup=False)
def collect_device_compliance(timer: func.TimerRequest) -> None:
    """Hourly: full snapshot of device compliance state."""
    graph = _graph_client()
    settings = GraphSettings.from_env()
    now = datetime.now(UTC)

    raw_items = graph.get_all(
        f"{settings.graph_base_url}{compliance.GRAPH_URL}",
        params=compliance.build_request_params(),
    )
    rows = compliance.transform(raw_items, now=now)
    written = _logs_writer().write(compliance.TABLE_STREAM, rows)

    store = _watermark_store()
    store.save("compliance", Watermark(last_run_utc=utcnow_iso()))
    logger.info("CollectDeviceCompliance: wrote %s rows", written)

    # Stale devices are derived from the same pull to save a Graph call.
    stale_settings = CollectorSettings.from_env()
    stale_rows = stale_devices.transform(raw_items, now=now, threshold_days=stale_settings.stale_device_threshold_days)
    stale_written = _logs_writer().write(stale_devices.TABLE_STREAM, stale_rows)
    store.save("stale_devices", Watermark(last_run_utc=utcnow_iso()))
    logger.info("CollectDeviceCompliance (derived stale devices): wrote %s rows", stale_written)


@app.function_name(name="CollectDefenderAlerts")
@app.timer_trigger(schedule="0 5 * * * *", arg_name="timer", run_on_startup=False)
def collect_defender_alerts(timer: func.TimerRequest) -> None:
    """Hourly (offset +5m): incremental Defender alert pull with dedup."""
    graph = _graph_client()
    settings = GraphSettings.from_env()
    collector_settings = CollectorSettings.from_env()
    now = datetime.now(UTC)

    store = _watermark_store()
    watermark = store.load("defender_alerts")

    raw_items = graph.get_all(
        f"{settings.graph_base_url}{defender_alerts.GRAPH_URL}",
        params=defender_alerts.build_request_params(watermark.last_run_utc),
    )
    rows = defender_alerts.transform(raw_items, now=now)
    new_rows, updated_ids = dedupe_by_id(
        rows, defender_alerts.dedup_id_field(), watermark.recent_ids, collector_settings.dedup_id_cache_size
    )

    written = _logs_writer().write(defender_alerts.TABLE_STREAM, new_rows)
    store.save("defender_alerts", Watermark(last_run_utc=utcnow_iso(), recent_ids=updated_ids))
    logger.info("CollectDefenderAlerts: wrote %s rows (of %s fetched)", written, len(rows))


@app.function_name(name="CollectSecureScore")
@app.timer_trigger(schedule="0 10 * * * *", arg_name="timer", run_on_startup=False)
def collect_secure_score(timer: func.TimerRequest) -> None:
    """Hourly (offset +10m): latest Secure Score snapshot."""
    graph = _graph_client()
    settings = GraphSettings.from_env()
    now = datetime.now(UTC)

    raw_items = graph.get_all(
        f"{settings.graph_base_url}{secure_score.GRAPH_URL}",
        params=secure_score.build_request_params(),
    )
    rows = secure_score.transform(raw_items, now=now)
    written = _logs_writer().write(secure_score.TABLE_STREAM, rows)

    _watermark_store().save("secure_score", Watermark(last_run_utc=utcnow_iso()))
    logger.info("CollectSecureScore: wrote %s rows", written)


@app.function_name(name="CollectSignInFailures")
@app.timer_trigger(schedule="0 15 * * * *", arg_name="timer", run_on_startup=False)
def collect_signin_failures(timer: func.TimerRequest) -> None:
    """Hourly (offset +15m): incremental sign-in failure pull with dedup."""
    graph = _graph_client()
    settings = GraphSettings.from_env()
    now = datetime.now(UTC)

    store = _watermark_store()
    watermark = store.load("signin_failures")
    collector_settings = CollectorSettings.from_env()

    raw_items = graph.get_all(
        f"{settings.graph_base_url}{signin_failures.GRAPH_URL}",
        params=signin_failures.build_request_params(watermark.last_run_utc),
    )
    rows = signin_failures.transform(raw_items, now=now)
    new_rows, updated_ids = dedupe_by_id(
        rows, signin_failures.dedup_id_field(), watermark.recent_ids, collector_settings.dedup_id_cache_size
    )

    written = _logs_writer().write(signin_failures.TABLE_STREAM, new_rows)
    store.save("signin_failures", Watermark(last_run_utc=utcnow_iso(), recent_ids=updated_ids))
    logger.info("CollectSignInFailures: wrote %s rows (of %s fetched)", written, len(rows))
