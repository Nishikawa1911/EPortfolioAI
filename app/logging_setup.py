# logging_setup.py - лог жүргізу: консоль + data/logs/app.log (айналмалы файл)
from __future__ import annotations

import logging
import os
import re
from logging.handlers import RotatingFileHandler

from .config import Settings

LOGGER_NAME = "eportfolio"

# 8-этап: логқа құпия мәндер түспеуі үшін (Gemini кілті, JWT, Bearer токен, URL ішіндегі key=...)
_SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{10,}"), "AIza***"),
    (re.compile(r"(?i)([?&]key=)[^&\s'\"]+"), r"\1***"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), r"\1***"),
    (re.compile(r"(?i)(api[_-]?key[\"'\s:=]+)[^\s,'\"]+"), r"\1***"),
]


def redact(text: str) -> str:
    for name in ("GEMINI_API_KEY", "EPORTFOLIO_SECRET"):
        value = os.environ.get(name, "")
        if len(value) >= 6:
            text = text.replace(value, "***")
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


class RedactingFormatter(logging.Formatter):
    """Хабарлама да, traceback те жазылмай тұрып тазартылады."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(settings: Settings) -> logging.Logger:
    """'eportfolio' логгерін бір рет бапталады (қайта шақырғанда қайталанбайды)."""
    logger = logging.getLogger(LOGGER_NAME)
    if getattr(logger, "_ep_configured", False):
        return logger
    logger.setLevel(getattr(logging, settings.log_level, logging.INFO))
    fmt = RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    logger.addHandler(console)

    try:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            settings.log_dir / "app.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    except OSError as exc:
        logger.warning("Лог файлын ашу мүмкін болмады (%s). Тек консольге жазылады.", exc.__class__.__name__)

    logger._ep_configured = True  # type: ignore[attr-defined]
    return logger
