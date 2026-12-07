# config.py - қауіпсіз конфигурация: .env файлы + орта айнымалылары (тек стандартты кітапханалар)
#
# Басымдық: нақты орта айнымалысы > .env файлы > әдепкі мән.
# Құпия мәндер (GEMINI_API_KEY, EPORTFOLIO_SECRET) кодта және репозиторийде сақталмайды.
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

BASE_DIR = Path(__file__).resolve().parent.parent


def parse_dotenv(text: str) -> Dict[str, str]:
    """.env мәтінін {KEY: VALUE} сөздігіне айналдырады. Бос мәндер еленбейді."""
    out: Dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key and value and not _is_placeholder(value):
            out[key] = value
    return out


def _is_placeholder(value: str) -> bool:
    """(9-этап) .env.example-дегі үлгі мән (мысалы your_gemini_api_key_here) өзгертілмей көшірілсе, ол бос саналады."""
    v = value.strip().lower()
    return v.startswith("your_") and v.endswith("_here")


def load_dotenv(path: Optional[Path] = None) -> int:
    """.env мәндерін os.environ-ға қосады (бар айнымалыны ауыстырмайды). Қосылған мән санын қайтарады."""
    path = path or (BASE_DIR / ".env")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return 0
    added = 0
    for key, value in parse_dotenv(text).items():
        if key not in os.environ:
            os.environ[key] = value
            added += 1
    return added


def _bool(value: Optional[str], default: bool) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _int(value: Optional[str], default: int) -> int:
    try:
        return int(value) if value and value.strip() else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    env: str
    data_dir: Path
    db_path: Path
    upload_dir: Path
    log_dir: Path
    static_dir: Path
    token_ttl: int
    enable_docs: bool
    seed_demo_users: bool
    log_level: str
    requirements_file: Path
    validate_on_upload: bool
    validator_max_runs: int
    practice_dir: Path = Path("data/practice_docs")   # 6-этап: сақталған практика құжаттары
    soffice_path: str = ""                            # 6-этап: LibreOffice (PDF экспорты)

    @property
    def is_production(self) -> bool:
        return self.env == "production"


def get_settings() -> Settings:
    """Ағымдағы орта айнымалыларынан баптауларды құрады (кэшсіз - тесттерге ыңғайлы)."""
    env = (os.environ.get("EPORTFOLIO_ENV") or "development").strip().lower()
    prod = env == "production"
    data_dir = Path(os.environ.get("EPORTFOLIO_DATA_DIR") or (BASE_DIR / "data"))
    db_path = Path(os.environ.get("EPORTFOLIO_DB_PATH") or (data_dir / "eportfolio.db"))
    return Settings(
        env=env,
        data_dir=data_dir,
        db_path=db_path,
        upload_dir=data_dir / "uploads",
        practice_dir=data_dir / "practice_docs",
        log_dir=data_dir / "logs",
        static_dir=BASE_DIR / "static",
        token_ttl=_int(os.environ.get("EPORTFOLIO_TOKEN_TTL_HOURS"), 12) * 3600,
        # Өндірісте Swagger және демо-аккаунттар әдепкіде өшірулі
        enable_docs=_bool(os.environ.get("EPORTFOLIO_ENABLE_DOCS"), not prod),
        seed_demo_users=_bool(os.environ.get("EPORTFOLIO_SEED_DEMO"), not prod),
        log_level=(os.environ.get("EPORTFOLIO_LOG_LEVEL") or "INFO").strip().upper(),
        # Document Validator
        requirements_file=Path(os.environ.get("EPORTFOLIO_REQUIREMENTS_FILE")
                               or (BASE_DIR / "config" / "document_requirements.json")),
        validate_on_upload=_bool(os.environ.get("EPORTFOLIO_VALIDATE_ON_UPLOAD"), True),
        validator_max_runs=_int(os.environ.get("EPORTFOLIO_VALIDATOR_MAX_RUNS"), 5),
        # 6-этап: DOCX -> PDF түрлендіргіш (LibreOffice). Бос болса, PATH-тан soffice / libreoffice ізделеді
        soffice_path=(os.environ.get("EPORTFOLIO_SOFFICE") or "").strip(),
    )
