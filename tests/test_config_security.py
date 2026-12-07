import os
import stat
import time

from app import config, security


def test_parse_dotenv_basic():
    text = 'A=1\n# comment\nB = "two words"\nexport C=3 # tail\nEMPTY=\nbad line\nQ=\'x\'\n'
    assert config.parse_dotenv(text) == {"A": "1", "B": "two words", "C": "3", "Q": "x"}


def test_load_dotenv_does_not_override_real_env(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("EP_TEST_A=from_file\nEP_TEST_B=from_file\n", encoding="utf-8")
    monkeypatch.setenv("EP_TEST_A", "real")
    monkeypatch.delenv("EP_TEST_B", raising=False)
    assert config.load_dotenv(f) == 1
    assert os.environ["EP_TEST_A"] == "real" and os.environ["EP_TEST_B"] == "from_file"
    monkeypatch.delenv("EP_TEST_B", raising=False)


def test_load_dotenv_missing_file(tmp_path):
    assert config.load_dotenv(tmp_path / "nope.env") == 0


def test_settings_development_defaults():
    s = config.get_settings()
    assert s.env == "development" and s.enable_docs and s.seed_demo_users
    assert s.db_path == s.data_dir / "eportfolio.db" and s.upload_dir == s.data_dir / "uploads"


def test_settings_production_hardened(monkeypatch):
    monkeypatch.setenv("EPORTFOLIO_ENV", "production")
    s = config.get_settings()
    assert s.is_production and not s.enable_docs and not s.seed_demo_users
    monkeypatch.setenv("EPORTFOLIO_ENABLE_DOCS", "1")
    assert config.get_settings().enable_docs


def test_settings_bad_ttl_falls_back(monkeypatch):
    monkeypatch.setenv("EPORTFOLIO_TOKEN_TTL_HOURS", "abc")
    assert config.get_settings().token_ttl == 12 * 3600


def test_password_hash_roundtrip():
    h = security.hash_password("secret123")
    assert security.verify_password("secret123", h)
    assert not security.verify_password("wrong", h)
    assert not security.verify_password("x", "no-dollar-sign")


def test_token_roundtrip_and_tamper():
    t = security.create_token(5, "teacher")
    assert security.decode_token(t)["sub"] == 5
    head, payload, sig = t.split(".")
    assert security.decode_token(f"{head}.{payload}x.{sig}") is None
    assert security.decode_token("garbage") is None


def test_token_expiry(monkeypatch):
    monkeypatch.setenv("EPORTFOLIO_TOKEN_TTL_HOURS", "1")
    t = security.create_token(1, "admin")
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 7200)
    assert security.decode_token(t) is None


def test_token_with_other_secret_rejected(monkeypatch):
    t = security.create_token(1, "admin")
    monkeypatch.setenv("EPORTFOLIO_SECRET", "another-secret")
    security.reset_secret_cache()
    assert security.decode_token(t) is None


def test_secret_file_generated_in_data_dir_when_no_env(monkeypatch):
    monkeypatch.delenv("EPORTFOLIO_SECRET")
    security.reset_secret_cache()
    key = security.get_secret()
    f = config.get_settings().data_dir / "secret.key"
    assert f.exists() and len(key) == 64
    if os.name == "posix":
        assert stat.S_IMODE(f.stat().st_mode) == 0o600
    security.reset_secret_cache()
    assert security.get_secret() == key  # қайта жүктегенде сол кілт
