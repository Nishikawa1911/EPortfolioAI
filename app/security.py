# security.py - құпиясөзді хэштеу және JWT (тек стандартты кітапханалар). Токен пішімі 1-нұсқамен бірдей.
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from typing import Optional

from .config import get_settings

logger = logging.getLogger("eportfolio.security")

_secret_cache: Optional[bytes] = None
_dummy_hash: Optional[str] = None
MIN_SECRET_LEN = 32

# 8-этап: барлық HTTP жауаптарына қосылатын қауіпсіздік тақырыптары (main.py middleware).
# index.html ішіндегі inline скрипттер мен onclick үшін 'unsafe-inline' қалдырылды; сыртқы скрипт жүктеуге тыйым салынады.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                                "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; "
                                "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"),
}


def get_secret() -> bytes:
    """Құпия кілт: EPORTFOLIO_SECRET > data/secret.key (жоқ болса өзі жасалады, git-ке түспейді)."""
    global _secret_cache
    if _secret_cache is not None:
        return _secret_cache
    env = os.environ.get("EPORTFOLIO_SECRET")
    settings = get_settings()
    if env:
        # 8-этап: өндірісте қысқа (оңай табылатын) кілтпен іске қосылмайды
        if len(env) < MIN_SECRET_LEN:
            if settings.is_production:
                raise RuntimeError(f"EPORTFOLIO_SECRET тым қысқа: өндірісте кемінде {MIN_SECRET_LEN} таңба қажет.")
            logger.warning("EPORTFOLIO_SECRET қысқа (%s таңба). Өндірісте кемінде %s таңба қажет.", len(env), MIN_SECRET_LEN)
        _secret_cache = env.encode()
        return _secret_cache
    key_file = settings.data_dir / "secret.key"
    if not key_file.exists():
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        key_file.write_text(secrets.token_hex(32))
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        logger.warning("Жаңа JWT кілті жасалды: %s (өндірісте EPORTFOLIO_SECRET орнатыңыз)", key_file.name)
    _secret_cache = key_file.read_text().strip().encode()
    return _secret_cache


def reset_secret_cache() -> None:
    """Тесттерге арналған: кэштелген кілтті тазалау."""
    global _secret_cache
    _secret_cache = None


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 120_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, _ = stored.split("$", 1)
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


def burn_password_check(password: str) -> None:
    """Пайдаланушы табылмағанда да хэштеу уақытын жұмсау (пошта бар-жоғын уақыт арқылы анықтауға қарсы)."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("dummy-password")
    verify_password(password, _dummy_hash)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(signing_input: str) -> str:
    return _b64(hmac.new(get_secret(), signing_input.encode(), hashlib.sha256).digest())


def password_fingerprint(password_hash: str) -> str:
    """8-этап: құпиясөз хэшінің қысқа ізі. Токенге жазылады: құпиясөз ауысса, бұрынғы токендер жарамсыз болады."""
    return hashlib.sha256(("pv:" + (password_hash or "")).encode()).hexdigest()[:16]


def create_token(user_id: int, role: str, pv: str = "") -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _b64(json.dumps(
        {"sub": user_id, "role": role, "pv": pv, "exp": int(time.time()) + get_settings().token_ttl}
    ).encode())
    return f"{header}.{payload}.{_sign(f'{header}.{payload}')}"


def decode_token(token: str) -> Optional[dict]:
    try:
        header, payload, sig = token.split(".")
        if not hmac.compare_digest(sig, _sign(f"{header}.{payload}")):
            return None
        data = json.loads(_unb64(payload))
        if data.get("exp", 0) < time.time():
            return None
        return data
    except Exception:
        return None
