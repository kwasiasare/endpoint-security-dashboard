"""Smoke tests for every page route in demo mode (httpx TestClient)."""
from __future__ import annotations

import pytest

PAGE_ROUTES = [
    "/",
    "/compliance",
    "/asr",
    "/alerts",
    "/stale-devices",
    "/ca-failures",
    "/automation",
]


@pytest.mark.parametrize("path", PAGE_ROUTES)
def test_page_returns_200(client, path):
    response = client.get(path)

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


@pytest.mark.parametrize("path", PAGE_ROUTES)
def test_page_shows_demo_badge(client, path):
    response = client.get(path)

    assert "Demo data" in response.text


def test_index_shows_stat_tiles(client):
    response = client.get("/")

    assert "Device compliance" in response.text
    assert "Secure score" in response.text
    assert "Open high-severity alerts" in response.text
    assert "Stale devices" in response.text


def test_compliance_page_renders_chart_canvas(client):
    response = client.get("/compliance")

    assert 'id="complianceChart"' in response.text


def test_stale_devices_page_lists_devices(client):
    response = client.get("/stale-devices")

    assert "<table" in response.text
    assert "contoso.com" in response.text


def test_automation_page_shows_summary_and_failures(client):
    response = client.get("/automation")

    assert "Recent failures" in response.text


def test_static_chart_js_is_served_locally(client):
    response = client.get("/static/js/chart.umd.min.js")

    assert response.status_code == 200
    assert len(response.content) > 10_000  # not a stub/placeholder


def test_nav_present_on_every_page(client):
    for path in PAGE_ROUTES:
        response = client.get(path)
        assert "Overview" in response.text
        assert "Compliance Trend" in response.text


def test_healthz_returns_ok(client):
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_data_freshness_shown_in_header(client):
    response = client.get("/")

    assert "Data as of" in response.text


def test_automation_nav_item_hidden_by_default(client):
    response = client.get("/")

    assert "Automation Activity" not in response.text


def test_automation_page_still_reachable_directly_when_nav_hidden(client):
    # The feature flag only hides the nav link — an operator who knows the
    # URL (or is validating the page before flipping the flag on) can still
    # load it directly.
    response = client.get("/automation")

    assert response.status_code == 200


def test_active_nav_link_has_aria_current(client):
    response = client.get("/compliance")

    assert 'href="/compliance" class="active" aria-current="page"' in response.text
