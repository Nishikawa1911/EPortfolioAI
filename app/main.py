# app/main.py - қолданба фабрикасы: конфигурация, лог, дерекқор, роутерлер, қате өңдеу, статикалық бет
from __future__ import annotations

import logging
import time

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, state
from .config import get_settings, load_dotenv
from .database import init_db
from .errors import register_error_handlers
from .logging_setup import setup_logging
from .routers import admin, auth, portfolio, practice, report, teacher, validator
from .security import SECURITY_HEADERS

TITLE = "Студенттердің E-Portfolio-сын жинақтау және бағалау AI қосымшасын құру"


def create_app() -> FastAPI:
    load_dotenv()                      # .env -> орта айнымалылары (нақты айнымалы басым)
    settings = get_settings()
    setup_logging(settings)
    logger = logging.getLogger("eportfolio.app")

    init_db()
    state.init_evaluator()

    docs = "/docs" if settings.enable_docs else None
    app = FastAPI(
        title=TITLE, version=__version__,
        docs_url=docs, redoc_url=None, openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    register_error_handlers(app)

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        # 8-этап: қауіпсіздік тақырыптары (Swagger беті CDN қолданатындықтан, оған CSP қойылмайды)
        for name, value in SECURITY_HEADERS.items():
            if name == "Content-Security-Policy" and request.url.path.startswith(("/docs", "/openapi")):
                continue
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        if not request.url.path.startswith("/static"):
            logger.info("%s %s -> %s (%.0f мс)", request.method, request.url.path,
                        response.status_code, (time.perf_counter() - start) * 1000)
        return response

    for module in (auth, portfolio, teacher, admin, report, practice, validator):
        app.include_router(module.router)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(settings.static_dir / "index.html")

    app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")
    logger.info("EPortfolioAI %s іске қосылды (орта: %s, демо-аккаунттар: %s, docs: %s)",
                __version__, settings.env, settings.seed_demo_users, settings.enable_docs)
    return app
