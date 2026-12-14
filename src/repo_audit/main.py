"""HTTP surface: the UI, the SSE audit stream and the public replay."""

from __future__ import annotations

import secrets
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, ratelimit
from .access import init_db as init_access_db
from .api import Settings, build_router
from .plans import AuditGate, PlanStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        load_dotenv()
        settings = Settings()
    if not settings.cookie_secret:
        # Local development without .env: sessions work but do not survive a
        # restart. Production sets AUDIT_COOKIE_SECRET.
        settings.cookie_secret = secrets.token_urlsafe(32)

    init_access_db(settings.db_path)
    ratelimit.init_db(settings.db_path)

    app = FastAPI(title="repo-audit", version=__version__)
    app.state.settings = settings
    app.state.plans = PlanStore(ttl=settings.plan_ttl)
    app.state.audit_gate = AuditGate()
    app.include_router(build_router())

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "service": "repo-audit", "version": __version__}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
