"""Environment-driven configuration for the dashboard app.

No I/O at import time — safe to import in tests before env vars are set by a
fixture.

This module intentionally duplicates the small ``_env``/``_env_int`` helper
shape in ``collectors/shared/config.py`` rather than sharing a package: the
two apps are separately deployed (App Service vs. Function App), have mostly
non-overlapping settings (workspace/demo-mode here vs. Graph/DCE/DCR/
watermark there), and the duplication is ~10 lines — not worth a shared
package dependency between two independently-deployable services.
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
    automation_page_enabled: bool

    @classmethod
    def from_env(cls) -> AppSettings:
        return cls(
            demo_mode=_truthy(os.environ.get("DEMO_DATA", "0")),
            app_title=os.environ.get("APP_TITLE", "Security Reporting Dashboard"),
            log_analytics_workspace_id=os.environ.get("LOG_ANALYTICS_WORKSPACE_ID"),
            stale_device_threshold_days=int(os.environ.get("STALE_DEVICE_THRESHOLD_DAYS", "30")),
            # EP-1's IdentityAutomationAudit_CL table isn't guaranteed to
            # exist yet (see kql/README.md "Note on queries 10 and 11") —
            # keep the nav item + page off by default until an operator has
            # confirmed the table is live.
            automation_page_enabled=_truthy(os.environ.get("AUTOMATION_PAGE_ENABLED", "0")),
        )


@lru_cache
def get_settings() -> AppSettings:
    return AppSettings.from_env()


def validate_settings(settings: AppSettings) -> None:
    """Fail fast at startup on unusable configuration, rather than letting
    ``app.data.get_data_source`` (also ``@lru_cache``d) raise the same error
    on every single request — ``lru_cache`` never caches an exception, so an
    un-validated misconfiguration keeps failing lazily, request after
    request, instead of once at boot."""
    if not settings.demo_mode and not settings.log_analytics_workspace_id:
        raise RuntimeError(
            "LOG_ANALYTICS_WORKSPACE_ID must be set when DEMO_DATA is not enabled."
        )
