"""Environment-driven configuration for the dashboard app.

No I/O at import time — safe to import in tests before env vars are set by a
fixture.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _truthy(value: str | None) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AppSettings:
    demo_mode: bool
    app_title: str
    log_analytics_workspace_id: str | None
    stale_device_threshold_days: int

    @classmethod
    def from_env(cls) -> AppSettings:
        return cls(
            demo_mode=_truthy(os.environ.get("DEMO_DATA", "0")),
            app_title=os.environ.get("APP_TITLE", "Security Reporting Dashboard"),
            log_analytics_workspace_id=os.environ.get("LOG_ANALYTICS_WORKSPACE_ID"),
            stale_device_threshold_days=int(os.environ.get("STALE_DEVICE_THRESHOLD_DAYS", "30")),
        )


@lru_cache
def get_settings() -> AppSettings:
    return AppSettings.from_env()
