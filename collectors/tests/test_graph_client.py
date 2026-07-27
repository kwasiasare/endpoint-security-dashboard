"""Unit tests for shared.graph_client — retry, pagination, error handling.

Uses a fake HttpTransport/TokenProvider so no network access or `requests`
behaviour is exercised.
"""
from __future__ import annotations

import pytest

from shared.graph_client import GraphApiError, GraphClient


class FakeResponse:
    def __init__(self, status_code: int, body: dict | None = None, headers: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}
        self.text = text or str(body)

    def json(self):
        return self._body


class FakeTokenProvider:
    def get_token(self, scope: str) -> str:
        return "fake-token"


class FakeTransport:
    def __init__(self, responses: list[FakeResponse]):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def request(self, method, url, headers=None, params=None, json=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params})
        return self._responses.pop(0)


def _client(transport: FakeTransport, sleep_calls: list[float] | None = None) -> GraphClient:
    sleeps = sleep_calls if sleep_calls is not None else []
    return GraphClient(
        token_provider=FakeTokenProvider(),
        transport=transport,
        max_retries=3,
        retry_backoff_seconds=0.01,
        sleep_fn=lambda s: sleeps.append(s),
    )


def test_get_returns_json_on_success():
    transport = FakeTransport([FakeResponse(200, {"value": [1, 2, 3]})])
    client = _client(transport)

    result = client.get("https://graph.microsoft.com/v1.0/devices")

    assert result == {"value": [1, 2, 3]}
    assert transport.calls[0]["method"] == "GET"


def test_get_retries_on_429_then_succeeds():
    sleeps: list[float] = []
    transport = FakeTransport(
        [
            FakeResponse(429, headers={"Retry-After": "0.01"}, text="throttled"),
            FakeResponse(200, {"value": []}),
        ]
    )
    client = _client(transport, sleeps)

    result = client.get("https://graph.microsoft.com/v1.0/devices")

    assert result == {"value": []}
    assert len(transport.calls) == 2
    assert sleeps == [0.01]


def test_get_raises_after_exhausting_retries():
    transport = FakeTransport([FakeResponse(503, text="down")] * 4)  # max_retries=3 => 1 + 3 attempts
    client = _client(transport)

    with pytest.raises(GraphApiError) as exc_info:
        client.get("https://graph.microsoft.com/v1.0/devices")

    assert exc_info.value.status_code == 503
    assert len(transport.calls) == 4


def test_get_does_not_retry_on_non_retryable_error():
    transport = FakeTransport([FakeResponse(403, text="forbidden")])
    client = _client(transport)

    with pytest.raises(GraphApiError) as exc_info:
        client.get("https://graph.microsoft.com/v1.0/devices")

    assert exc_info.value.status_code == 403
    assert len(transport.calls) == 1


def test_get_all_pages_follows_next_link():
    transport = FakeTransport(
        [
            FakeResponse(200, {"value": [{"id": "1"}], "@odata.nextLink": "https://graph.microsoft.com/v1.0/page2"}),
            FakeResponse(200, {"value": [{"id": "2"}]}),
        ]
    )
    client = _client(transport)

    items = client.get_all("https://graph.microsoft.com/v1.0/devices")

    assert items == [{"id": "1"}, {"id": "2"}]
    assert transport.calls[1]["url"] == "https://graph.microsoft.com/v1.0/page2"
    # nextLink already encodes params, so the second call shouldn't repeat params.
    assert transport.calls[1]["params"] is None
