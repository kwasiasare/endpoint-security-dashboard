"""Authentication for the dashboard.

**Production (cloud):** authentication is handled entirely by Azure App
Service Easy Auth / Entra ID, configured in
``infra/modules/appService.bicep`` (``authsettingsV2`` with the Entra
provider, ``unauthenticatedClientAction: RedirectToLoginPage``). The platform
rejects unauthenticated requests *before* they reach this app, so there is no
OAuth/OIDC code in the app itself — only a thin reader for the identity
headers Easy Auth injects once a request is authenticated
(``X-MS-CLIENT-PRINCIPAL-NAME`` / ``X-MS-CLIENT-PRINCIPAL-ID``), used purely
for display ("signed in as ...") in the nav bar.

**Demo mode (``DEMO_DATA=1``):** there is no platform in front of the app
(it's running on a laptop), so authentication is bypassed entirely and a
fixed demo identity is shown. This is intentional and documented — demo mode
must never be enabled on a deployed, internet-reachable instance.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.config import get_settings


@dataclass(frozen=True)
class CurrentUser:
    display_name: str
    is_demo: bool


def get_current_user(request: Request) -> CurrentUser:
    settings = get_settings()
    if settings.demo_mode:
        return CurrentUser(display_name="Demo User", is_demo=True)

    principal_name = request.headers.get("X-MS-CLIENT-PRINCIPAL-NAME")
    return CurrentUser(display_name=principal_name or "Authenticated User", is_demo=False)
