# 9-этап: жариялауға дайындық тексерістері (репозиторий тазалығы, конфигурация, құжаттама)
import re
import subprocess
from pathlib import Path

from app.config import parse_dotenv

ROOT = Path(__file__).resolve().parent.parent


def test_placeholder_key_is_ignored():
    env = parse_dotenv("GEMINI_API_KEY=your_gemini_api_key_here\nGEMINI_MODEL=gemini-2.5-flash\n")
    assert "GEMINI_API_KEY" not in env and env["GEMINI_MODEL"] == "gemini-2.5-flash"


def test_real_looking_key_is_kept():
    assert parse_dotenv("GEMINI_API_KEY=abc123")["GEMINI_API_KEY"] == "abc123"


def test_readme_exists_and_covers_setup():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for needle in ("GEMINI_API_KEY", ".env.example", "requirements.txt", "pytest", "EPORTFOLIO_SECRET",
                   "uvicorn main:app", "data/"):
        assert needle in text, needle


def test_gitignore_blocks_secrets_and_data():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for rule in (".env", ".env.*", "!.env.example", "secret.key", "data/", "*.db", "__pycache__/", "*.log"):
        assert rule in lines, rule


def test_requirements_cover_runtime_imports():
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for pkg in ("fastapi", "uvicorn", "python-multipart", "pypdf", "google-genai", "pydantic"):
        assert pkg in req, pkg


def test_no_real_secrets_in_tracked_text_files():
    pattern = re.compile(r"AIza[0-9A-Za-z_\-]{35}")   # нақты Google API кілтінің пішімі (39 таңба)
    hits = []
    for p in ROOT.rglob("*"):
        if any(part in (".git", "__pycache__", "data", ".pytest_cache") for part in p.parts) or not p.is_file():
            continue
        if p.suffix.lower() not in (".py", ".md", ".txt", ".json", ".html", ".example", ".ini", ".sh", ".bat", ".yml", ".yaml", ".env"):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        if p.name == "test_stage8_security.py":
            continue   # әдейі жасалған жалған кілттер (лог жасыру тесті)
        if pattern.search(text):
            hits.append(str(p.relative_to(ROOT)))
    assert hits == []


def test_create_admin_cli(monkeypatch):
    monkeypatch.setenv("EPORTFOLIO_ENV", "production")
    monkeypatch.setenv("EPORTFOLIO_SECRET", "x" * 40)
    from app.config import get_settings
    if hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()
    from app import create_admin
    from app.database import connection
    assert create_admin.main(["--email", "Boss@College.kz", "--name", "Бас әкімші"], password="StrongPass1") == 0
    with connection() as conn:
        row = conn.execute("SELECT role, is_active, password_hash FROM users WHERE email='boss@college.kz'").fetchone()
        demo = conn.execute("SELECT COUNT(*) FROM users WHERE email LIKE '%@aogu.kz'").fetchone()[0]
    assert row["role"] == "admin" and row["is_active"] == 1 and "StrongPass1" not in row["password_hash"]
    assert demo == 0                                  # өндірісте демо-аккаунттар жасалмайды
    assert create_admin.main(["--email", "boss@college.kz"], password="StrongPass1") == 1   # қайталанған пошта
    assert create_admin.main(["--email", "x@college.kz"], password="short") == 1            # қысқа құпиясөз
