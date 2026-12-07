# errors.py - бірыңғай қате өңдеу: сервистер AppError лақтырады, тіркеуші оны JSON-ға айналдырады
from __future__ import annotations

import logging

logger = logging.getLogger("eportfolio.errors")

GENERIC_500 = "Серверде күтпеген қате орын алды. Кейінірек қайталап көріңіз."


class AppError(Exception):
    """Бизнес-логика қатесі. FastAPI-ға тәуелсіз, сондықтан сервистерді жеке тестілеуге болады."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def register_error_handlers(app) -> None:
    from fastapi import Request
    from fastapi.responses import JSONResponse

    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        # Толық ақпарат тек логта; пайдаланушыға техникалық мәлімет көрсетілмейді
        logger.error("Өңделмеген қате: %s %s", request.method, request.url.path, exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": GENERIC_500})
