# access.py - рұқсат шектеулері (FastAPI-ға тәуелсіз): оқытушы тек өзіне тағайындалған студенттермен жұмыс істейді.
# Әкімші - барлығын, студент - тек өзін көреді.
from __future__ import annotations

import logging
from typing import Set

from ..errors import AppError

logger = logging.getLogger("eportfolio.access")


def assigned_student_ids(conn, teacher_id: int) -> Set[int]:
    return {r[0] for r in conn.execute("SELECT student_id FROM teacher_students WHERE teacher_id=?", (teacher_id,))}


def require_student_access(conn, user: dict, student_id: int) -> None:
    """Студент жоқ -> 404; оқытушыға тағайындалмаған -> 403; студент басқа біреудің деректеріне -> 403."""
    if user["role"] == "admin":
        return
    if user["role"] == "student":
        if user["id"] != student_id:
            raise AppError(403, "Бұл деректерге рұқсатыңыз жоқ.")
        return
    if conn.execute("SELECT 1 FROM users WHERE id=? AND role='student'", (student_id,)).fetchone() is None:
        raise AppError(404, "Студент табылмады.")
    if conn.execute("SELECT 1 FROM teacher_students WHERE teacher_id=? AND student_id=?",
                    (user["id"], student_id)).fetchone() is None:
        logger.warning("Оқытушы id=%s тағайындалмаған студентке (id=%s) қол жеткізбек болды", user["id"], student_id)
        raise AppError(403, "Бұл студент сізге тағайындалмаған.")


def require_portfolio_access(conn, user: dict, portfolio_id: int):
    """Жетістік жолын қайтарады; жоқ -> 404, рұқсат жоқ -> 403 (студент үшін 404, жетістіктің бар екенін ашпау үшін)."""
    row = conn.execute("SELECT * FROM portfolios WHERE id=?", (portfolio_id,)).fetchone()
    if row is None:
        raise AppError(404, "Жетістік табылмады.")
    if user["role"] == "student":
        if row["user_id"] != user["id"]:
            raise AppError(404, "Жетістік табылмады.")
        return row
    require_student_access(conn, user, row["user_id"])
    return row
