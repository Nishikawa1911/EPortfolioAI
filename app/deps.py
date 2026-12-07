# deps.py - FastAPI тәуелділіктері: ағымдағы пайдаланушы және рөлдерді тексеру
from __future__ import annotations

import logging
from typing import Optional

from fastapi import Depends, Header, HTTPException

from .database import connection
from .services.auth_service import user_from_token

logger = logging.getLogger("eportfolio.deps")


def current_user(authorization: Optional[str] = Header(None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Жүйеге кіру қажет.")
    with connection() as conn:
        user = user_from_token(conn, authorization[7:])
    if user is None:
        logger.info("Жарамсыз немесе мерзімі өткен токен")
        raise HTTPException(status_code=401, detail="Сессия мерзімі аяқталды. Қайта кіріңіз.")
    return user


def require_role(*roles: str):
    def dep(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            logger.warning("Рұқсат жоқ: user_id=%s рөлі=%s, талап етілетін=%s", user["id"], user["role"], roles)
            raise HTTPException(status_code=403, detail="Бұл әрекетке рұқсатыңыз жоқ.")
        return user
    return dep
