"""Test fixtures: force demo mode before the app (and its cached settings)
are imported, so every test in this suite runs against fixture data with
zero network calls.
"""
from __future__ import annotations

import os

import pytest

os.environ["DEMO_DATA"] = "1"
os.environ["APP_TITLE"] = "Security Reporting Dashboard (Test)"


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
