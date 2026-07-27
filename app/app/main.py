"""FastAPI application factory for the Security Reporting Dashboard."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import get_settings, validate_settings
from app.routes.pages import router as pages_router

BASE_DIR = Path(__file__).resolve().parent

logger = logging.getLogger("app.main")


def create_app() -> FastAPI:
    settings = get_settings()
    validate_settings(settings)  # fail fast at startup, not per-request

    app = FastAPI(title=settings.app_title)
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    app.include_router(pages_router)

    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

    # Renders the same header/nav/footer chrome as every other page instead
    # of FastAPI's bare default 500 response, so an unhandled error (e.g. a
    # Log Analytics outage that a per-panel try/except in routes/pages.py
    # didn't already contain) still looks like part of the app.
    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled exception serving %s", request.url.path)
        return templates.TemplateResponse(
            request,
            "error.html",
            {
                "request": request,
                "app_title": settings.app_title,
                "demo_mode": settings.demo_mode,
                "nav_items": [],
                "active_path": "",
                "data_as_of": None,
            },
            status_code=500,
        )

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
