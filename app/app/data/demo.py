"""Demo-mode data source — serves realistic fixture data with zero network
calls, so the dashboard is fully viewable offline (``DEMO_DATA=1``).

Fixtures live in ``app/fixtures/*.json`` and were produced by
``scripts/generate_demo_fixtures.py`` (deterministic, seeded — re-run that
script to regenerate rather than hand-editing the JSON).
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


@lru_cache
def _load(name: str) -> list[dict[str, Any]]:
    with open(FIXTURES_DIR / name, encoding="utf-8") as f:
        return json.load(f)


class DemoDataSource:
    def compliance_trend(self, days: int = 14) -> list[dict[str, Any]]:
        return _load("compliance_trend.json")

    def asr_hits_by_rule(self) -> list[dict[str, Any]]:
        return _load("asr_hits_by_rule.json")

    def alert_severity_mix(self) -> list[dict[str, Any]]:
        return _load("alert_severity_mix.json")

    def stale_devices(self) -> list[dict[str, Any]]:
        return _load("stale_devices.json")

    def ca_failure_hotspots(self) -> list[dict[str, Any]]:
        return _load("ca_failure_hotspots.json")

    def secure_score_trend(self, days: int = 30) -> list[dict[str, Any]]:
        return _load("secure_score_trend.json")

    def automation_activity_summary(self) -> list[dict[str, Any]]:
        return _load("automation_summary.json")

    def automation_recent_failures(self) -> list[dict[str, Any]]:
        return _load("automation_failures.json")

    def collector_health(self) -> list[dict[str, Any]]:
        return _load("collector_health.json")
