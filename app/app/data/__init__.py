"""Data access layer for the dashboard.

Both ``live.LogAnalyticsDataSource`` and ``demo.DemoDataSource`` implement
the :class:`interface.SecurityDataSource` protocol, so routes depend only on
the interface and never know which backend is serving a request.
"""
from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.data.interface import SecurityDataSource


@lru_cache
def get_data_source() -> SecurityDataSource:
    """FastAPI dependency: returns the demo or live data source based on
    ``DEMO_DATA``. Cached (one instance per process) since both
    implementations are stateless / hold only a client handle.

    Required settings are validated once at startup (``app.main.create_app``
    calls ``config.validate_settings``), so ``settings.log_analytics_workspace_id``
    is guaranteed non-empty here whenever ``demo_mode`` is false.
    """
    settings = get_settings()
    if settings.demo_mode:
        from app.data.demo import DemoDataSource

        return DemoDataSource()

    from app.data.live import LogAnalyticsDataSource

    return LogAnalyticsDataSource(workspace_id=settings.log_analytics_workspace_id)
