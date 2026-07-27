"""Environment-driven configuration for the collector functions.

All settings are read from environment variables (Function App settings in
Azure, ``local.settings.json`` locally). Nothing here performs I/O at import
time, so the module is safe to import in unit tests.

This module intentionally duplicates the small ``_env``/``_env_int`` helper
shape in ``app/app/config.py`` rather than sharing a package — see that
module's docstring for why (two separately-deployed apps, small overlap).
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class GraphSettings:
    """Credentials/config for calling Microsoft Graph."""

    tenant_id: str | None
    client_id: str | None
    client_secret: str | None
    authority_host: str = "https://login.microsoftonline.com"
    graph_base_url: str = "https://graph.microsoft.com/v1.0"
    graph_beta_url: str = "https://graph.microsoft.com/beta"
    scope: str = "https://graph.microsoft.com/.default"
    request_timeout_seconds: int = 30
    max_retries: int = 4
    retry_backoff_seconds: float = 1.5

    @classmethod
    def from_env(cls) -> GraphSettings:
        return cls(
            tenant_id=_env("GRAPH_TENANT_ID"),
            client_id=_env("GRAPH_CLIENT_ID"),
            client_secret=_env("GRAPH_CLIENT_SECRET"),
            request_timeout_seconds=_env_int("GRAPH_TIMEOUT_SECONDS", 30),
            max_retries=_env_int("GRAPH_MAX_RETRIES", 4),
        )


@dataclass(frozen=True)
class LogsIngestionSettings:
    """Config for writing to Log Analytics custom tables via the Logs
    Ingestion API (DCE + DCR)."""

    dce_endpoint: str | None
    dcr_immutable_id: str | None
    max_retries: int = 4
    retry_backoff_seconds: float = 1.5
    batch_size: int = 500

    @classmethod
    def from_env(cls) -> LogsIngestionSettings:
        return cls(
            dce_endpoint=_env("LOGS_DCE_ENDPOINT"),
            dcr_immutable_id=_env("LOGS_DCR_IMMUTABLE_ID"),
            max_retries=_env_int("LOGS_MAX_RETRIES", 4),
            batch_size=_env_int("LOGS_BATCH_SIZE", 500),
        )


@dataclass(frozen=True)
class WatermarkSettings:
    """Config for the blob-backed watermark/dedup store."""

    storage_connection_string: str | None
    container_name: str = "collector-watermarks"

    @classmethod
    def from_env(cls) -> WatermarkSettings:
        return cls(
            storage_connection_string=_env("AzureWebJobsStorage"),
            container_name=_env("WATERMARK_CONTAINER", "collector-watermarks"),
        )


@dataclass(frozen=True)
class CollectorSettings:
    """Behavioural knobs shared across collectors."""

    stale_device_threshold_days: int = 30
    signin_lookback_hours: int = 26  # slight overlap beyond the hourly timer
    dedup_id_cache_size: int = 2000

    @classmethod
    def from_env(cls) -> CollectorSettings:
        return cls(
            stale_device_threshold_days=_env_int("STALE_DEVICE_THRESHOLD_DAYS", 30),
            signin_lookback_hours=_env_int("SIGNIN_LOOKBACK_HOURS", 26),
            dedup_id_cache_size=_env_int("DEDUP_ID_CACHE_SIZE", 2000),
        )
