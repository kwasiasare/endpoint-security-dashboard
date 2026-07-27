"""FastAPI application factory for the Security Reporting Dashboard."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.routes.pages import router as pages_router

BASE_DIR = Path(__file__).resolve().parent


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_title)
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    app.include_router(pages_router)

    # Liveness/readiness probe for the container HEALTHCHECK, ACA/AKS probes,
    # and any future load balancer. Deliberately outside pages_router: no
    # auth dependency and no data-source dependency, so it stays "up" even if
    # the Log Analytics workspace is unreachable in live mode — it answers
    # "is the process serving requests", not "is the data pipeline healthy".
    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
