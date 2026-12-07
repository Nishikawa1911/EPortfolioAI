# auth_service.py - тіркелу, кіру, пайдаланушыны токен бойынша алу
from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
from typing import Dict, List, Optional

from ..errors import AppError
from ..security import (burn_password_check, create_token, decode_token, hash_password, password_fingerprint,
                        verify_password)

logger = logging.getLogger("eportfolio.auth")

# 8-этап: енгізу шектері
MAX_NAME, MAX_EMAIL, MAX_GROUP, MIN_PASSWORD, MAX_PASSWORD = 120, 254, 50, 6, 128
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")

# 8-этап: құпиясөзді іріктеуден қорғау - бір поштаға 15 минутта 5 сәтсіз әрекеттен кейін уақытша бұғат
LOGIN_MAX_FAILS, LOGIN_WINDOW = 5, 15 * 60
_fails: Dict[str, List[float]] = {}
_fails_lock = threading.Lock()


def reset_login_throttle() -> None:
    with _fails_lock:
        _fails.clear()


def _recent_fails(email: str, now: float) -> List[float]:
    items = [t for t in _fails.get(email, []) if now - t < LOGIN_WINDOW]
    if items:
        _fails[email] = items
    else:
        _fails.pop(email, None)
    return items


def _mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return (name[:1] + "***@" + domain) if domain else "***"


def token_for(user: dict) -> str:
    return create_token(user["id"], user["role"], password_fingerprint(user["password_hash"]))


def public_user(u: dict) -> dict:
    return {"id": u["id"], "full_name": u["full_name"], "email": u["email"],
            "role": u["role"], "group_name": u["group_name"]}


def register_student(conn, full_name: str, email: str, password: str, group_name: str = "") -> dict:
    name, email, group_name = full_name.strip(), email.strip().lower(), (group_name or "").strip()
    if len(name) < 3 or len(name) > MAX_NAME:
        raise AppError(400, f"Аты-жөні 3-{MAX_NAME} таңба болуы керек.")
    if len(email) > MAX_EMAIL or not EMAIL_RE.match(email):
        raise AppError(400, "Электрондық пошта форматы қате.")
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise AppError(400, f"Құпиясөз {MIN_PASSWORD}-{MAX_PASSWORD} таңба болуы керек.")
    if len(group_name) > MAX_GROUP:
        raise AppError(400, f"Топ атауы {MAX_GROUP} таңбадан аспауы керек.")
    try:
        cur = conn.execute(
            "INSERT INTO users(full_name, email, password_hash, role, group_name) VALUES (?,?,?,?,?)",
            (name, email, hash_password(password), "student", group_name),
        )
        conn.commit()
        user = dict(conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone())
    except sqlite3.IntegrityError:
        raise AppError(409, "Бұл пошта бұрын тіркелген.")
    logger.info("Жаңа студент тіркелді: id=%s", user["id"])
    return {"token": token_for(user), "user": public_user(user)}


def login(conn, email: str, password: str) -> dict:
    email = (email or "").strip().lower()[:MAX_EMAIL]
    password = password or ""
    now = time.time()
    with _fails_lock:
        if len(_recent_fails(email, now)) >= LOGIN_MAX_FAILS:
            logger.warning("Кіру уақытша бұғатталды (көп сәтсіз әрекет): %s", _mask(email))
            raise AppError(429, "Тым көп сәтсіз әрекет. 15 минуттан кейін қайталап көріңіз.")
    row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if len(password) > MAX_PASSWORD:
        row, password = None, password[:MAX_PASSWORD]
    if row is None or not verify_password(password, row["password_hash"]):
        if row is None:
            burn_password_check(password)
        with _fails_lock:
            _fails.setdefault(email, []).append(now)
        logger.warning("Кіру сәтсіз: %s (%s)", "пайдаланушы табылмады" if row is None else f"құпиясөз қате, id={row['id']}",
                       _mask(email))
        raise AppError(401, "Пошта немесе құпиясөз қате.")
    with _fails_lock:
        _fails.pop(email, None)
    user = dict(row)
    if not user.get("is_active", 1):
        logger.warning("Бұғатталған аккаунт кіруге тырысты: id=%s", user["id"])
        raise AppError(403, "Аккаунтыңыз бұғатталған. Әкімшіге хабарласыңыз.")
    logger.info("Кіру сәтті: id=%s, рөл=%s", user["id"], user["role"])
    return {"token": token_for(user), "user": public_user(user)}


def user_from_token(conn, token: str) -> Optional[dict]:
    """Токен жарамды және пайдаланушы бар болса - оның жолы, әйтпесе None."""
    payload = decode_token(token)
    if not payload:
        return None
    row = conn.execute("SELECT * FROM users WHERE id = ?", (payload.get("sub"),)).fetchone()
    if row is None or not row["is_active"]:
        return None  # бұғатталған пайдаланушының токені бірден күшін жояды
    if payload.get("pv") != password_fingerprint(row["password_hash"]):
        return None  # 8-этап: құпиясөз ауысқан (немесе токен ескі пішімде) - қайта кіру керек
    return dict(row)
