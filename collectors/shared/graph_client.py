"""Minimal Microsoft Graph REST client with pagination and retry.

Design goals:
- No hard dependency on the Azure Functions runtime.
- The HTTP layer and token provider are injected so unit tests never touch
  the network.
- Retries with exponential backoff on 429/5xx, honouring ``Retry-After``.
- Transparent ``@odata.nextLink`` pagination via :meth:`get_all_pages`.

This module intentionally implements calls with plain HTTP (``requests``)
rather than the Microsoft Graph SDK to keep the collector's dependency
surface small and the transform logic easy to unit test with canned JSON.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from typing import Any, Protocol

logger = logging.getLogger("collectors.graph_client")

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class TokenProvider(Protocol):
    """Anything that can hand back a bearer token string for a scope."""

    def get_token(self, scope: str) -> str: ...


class HttpTransport(Protocol):
    """The subset of ``requests``-like behaviour the client needs.

    Kept as a Protocol so tests can supply a fake without importing
    ``requests`` at all.
    """

    def request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        timeout: float | None = None,
    ) -> HttpResponse: ...


class HttpResponse(Protocol):
    status_code: int

    def json(self) -> Any: ...

    @property
    def headers(self) -> dict[str, str]: ...

    @property
    def text(self) -> str: ...


class GraphApiError(RuntimeError):
    """Raised when a Graph call fails after retries are exhausted."""

    def __init__(self, status_code: int, url: str, body: str):
        super().__init__(f"Graph request to {url} failed with {status_code}: {body[:500]}")
        self.status_code = status_code
        self.url = url
        self.body = body


class ClientCredentialTokenProvider:
    """Acquires app-only tokens via MSAL client-credentials flow.

    Imports ``msal`` lazily so unit tests that never construct this class
    don't need the dependency installed.
    """

    def __init__(self, tenant_id: str, client_id: str, client_secret: str,
                 authority_host: str = "https://login.microsoftonline.com"):
        self._tenant_id = tenant_id
        self._client_id = client_id
        self._client_secret = client_secret
        self._authority = f"{authority_host}/{tenant_id}"
        self._app = None

    def _get_app(self):
        if self._app is None:
            import msal  # local import: keep msal optional for tests

            self._app = msal.ConfidentialClientApplication(
                client_id=self._client_id,
                client_credential=self._client_secret,
                authority=self._authority,
            )
        return self._app

    def get_token(self, scope: str) -> str:
        app = self._get_app()
        result = app.acquire_token_silent([scope], account=None)
        if not result:
            result = app.acquire_token_for_client(scopes=[scope])
        if "access_token" not in result:
            raise RuntimeError(
                f"Failed to acquire Graph token: {result.get('error')}: "
                f"{result.get('error_description')}"
            )
        return result["access_token"]


class GraphClient:
    """Thin, retrying, paginating wrapper around Microsoft Graph REST calls."""

    def __init__(
        self,
        token_provider: TokenProvider,
        transport: HttpTransport,
        scope: str = "https://graph.microsoft.com/.default",
        timeout_seconds: float = 30,
        max_retries: int = 4,
        retry_backoff_seconds: float = 1.5,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self._token_provider = token_provider
        self._transport = transport
        self._scope = scope
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._backoff = retry_backoff_seconds
        self._sleep = sleep_fn

    def _headers(self) -> dict[str, str]:
        token = self._token_provider.get_token(self._scope)
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "ConsistencyLevel": "eventual",
        }

    def get(self, url: str, params: dict[str, Any] | None = None) -> Any:
        """GET a single Graph resource/page, returning the parsed JSON body."""
        attempt = 0
        while True:
            attempt += 1
            response = self._transport.request(
                "GET", url, headers=self._headers(), params=params, timeout=self._timeout
            )
            if response.status_code < 300:
                return response.json()

            if response.status_code in RETRYABLE_STATUS_CODES and attempt <= self._max_retries:
                retry_after = response.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else self._backoff * (2 ** (attempt - 1))
                logger.warning(
                    "Graph call to %s returned %s (attempt %s/%s); retrying in %.1fs",
                    url, response.status_code, attempt, self._max_retries, delay,
                )
                self._sleep(delay)
                continue

            raise GraphApiError(response.status_code, url, response.text)

    def get_all_pages(self, url: str, params: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
        """Yield every ``value`` item across all pages, following ``@odata.nextLink``."""
        next_url: str | None = url
        next_params: dict[str, Any] | None = params
        while next_url:
            body = self.get(next_url, params=next_params)
            yield from body.get("value", [])
            next_url = body.get("@odata.nextLink")
            next_params = None  # nextLink already encodes query params

    def get_all(self, url: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return list(self.get_all_pages(url, params=params))
