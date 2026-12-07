# practice_tasks.py - 6-этап: өндірістік практика тапсырмалары (FastAPI-ға тәуелсіз).
# Оқытушы өз студентіне тапсырма береді, студент өзі де қоса алады. Студент орындалу күйі мен есебін жазады,
# оқытушы "қабылданды / түзету қажет" деп белгілеп, пікір қалдырады. Қабылданған тапсырманы студент өзгерте алмайды.
from __future__ import annotations

import logging
import re
from datetime import date
from typing import List, Optional

from ..constants import STAFF_ROLES
from ..errors import AppError
from . import access

logger = logging.getLogger("eportfolio.practice_tasks")

STUDENT_TASK_STATUSES = ("todo", "in_progress", "done")
TASK_STATUSES = STUDENT_TASK_STATUSES + ("accepted", "revise")
TASK_STATUS_NAMES = {"todo": "Орындалмаған", "in_progress": "Орындалуда", "done": "Орындалды (тексеруге)",
                     "accepted": "Қабылданды", "revise": "Түзету қажет"}
MAX_TITLE, MAX_TEXT, MAX_TASKS = 200, 5000, 200


def _clean_date(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise AppError(400, "Мерзім форматы қате (ЖЖЖЖ-АА-КК).")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise AppError(400, "Мерзім форматы қате (ЖЖЖЖ-АА-КК).")
    return value


def _clean_text(value: Optional[str], limit: int, field: str) -> str:
    value = (value or "").strip()
    if len(value) > limit:
        raise AppError(400, f"«{field}» өрісі тым ұзын (ең көбі {limit} таңба).")
    return value


def _row(r) -> dict:
    d = dict(r)
    d["status_name"] = TASK_STATUS_NAMES.get(d["status"], d["status"])
    return d


def list_for(conn, student_id: int) -> List[dict]:
    rows = conn.execute(
        "SELECT t.*, u.full_name AS created_by_name, u.role AS created_by_role FROM practice_tasks t "
        "LEFT JOIN users u ON u.id=t.created_by WHERE t.user_id=? ORDER BY t.due_date='' , t.due_date, t.id",
        (student_id,)).fetchall()
    return [_row(r) for r in rows]


def _target(conn, user: dict, student_id: Optional[int]) -> int:
    if user["role"] == "student":
        return user["id"]
    if user["role"] not in STAFF_ROLES:
        raise AppError(403, "Бұл әрекетке рұқсатыңыз жоқ.")
    if student_id is None:
        raise AppError(400, "Студентті көрсетіңіз (student_id).")
    if conn.execute("SELECT 1 FROM users WHERE id=? AND role='student'", (student_id,)).fetchone() is None:
        raise AppError(404, "Студент табылмады.")
    access.require_student_access(conn, user, student_id)
    return student_id


def list_tasks(conn, user: dict, student_id: Optional[int] = None) -> List[dict]:
    return list_for(conn, _target(conn, user, student_id))


def _get(conn, user: dict, task_id: int):
    row = conn.execute("SELECT * FROM practice_tasks WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise AppError(404, "Тапсырма табылмады.")
    if user["role"] == "student":
        if row["user_id"] != user["id"]:
            raise AppError(404, "Тапсырма табылмады.")   # бөтен тапсырманың бар екенін ашпаймыз
    else:
        access.require_student_access(conn, user, row["user_id"])
    return row


def create_task(conn, user: dict, title: str, description: str = "", due_date: str = "",
                student_id: Optional[int] = None) -> dict:
    sid = _target(conn, user, student_id)
    title = _clean_text(title, MAX_TITLE, "Тақырып")
    if not title:
        raise AppError(400, "Тапсырма тақырыбын жазыңыз.")
    description = _clean_text(description, MAX_TEXT, "Сипаттама")
    due = _clean_date(due_date)
    if conn.execute("SELECT COUNT(*) FROM practice_tasks WHERE user_id=?", (sid,)).fetchone()[0] >= MAX_TASKS:
        raise AppError(400, "Тапсырмалар саны шегіне жетті.")
    task_id = conn.execute(
        "INSERT INTO practice_tasks(user_id, title, description, due_date, created_by) VALUES (?,?,?,?,?)",
        (sid, title, description, due, user["id"])).lastrowid
    conn.commit()
    logger.info("Практика тапсырмасы қосылды: id=%s, student_id=%s, кім=%s", task_id, sid, user["id"])
    return _row(conn.execute("SELECT * FROM practice_tasks WHERE id=?", (task_id,)).fetchone())


def update_task(conn, user: dict, task_id: int, data: dict) -> dict:
    row = _get(conn, user, task_id)
    staff = user["role"] in STAFF_ROLES
    changes = {}
    if staff:
        if data.get("status") is not None:
            if data["status"] not in TASK_STATUSES:
                raise AppError(400, "Белгісіз күй.")
            changes["status"] = data["status"]
        if data.get("teacher_comment") is not None:
            changes["teacher_comment"] = _clean_text(data["teacher_comment"], MAX_TEXT, "Пікір")
        if data.get("student_report") is not None:
            raise AppError(403, "Есепті тек студент жазады.")
    else:
        if row["status"] == "accepted":
            raise AppError(409, "Тапсырма қабылданған, оны өзгертуге болмайды.")
        if data.get("teacher_comment") is not None:
            raise AppError(403, "Пікірді тек оқытушы жазады.")
        if data.get("status") is not None:
            if data["status"] in TASK_STATUSES and data["status"] not in STUDENT_TASK_STATUSES:
                raise AppError(403, "Бұл күйді тек оқытушы қояды.")
            if data["status"] not in STUDENT_TASK_STATUSES:
                raise AppError(400, "Белгісіз күй.")
            changes["status"] = data["status"]
        if data.get("student_report") is not None:
            changes["student_report"] = _clean_text(data["student_report"], MAX_TEXT, "Есеп")
    # тақырып / сипаттама / мерзім: оқытушы - кез келген тапсырмада; студент - тек өзі қосқан тапсырмада
    if any(data.get(k) is not None for k in ("title", "description", "due_date")):
        if not staff and row["created_by"] != user["id"]:
            raise AppError(403, "Оқытушы берген тапсырманың мазмұнын өзгертуге болмайды.")
        if data.get("title") is not None:
            changes["title"] = _clean_text(data["title"], MAX_TITLE, "Тақырып")
            if not changes["title"]:
                raise AppError(400, "Тапсырма тақырыбын жазыңыз.")
        if data.get("description") is not None:
            changes["description"] = _clean_text(data["description"], MAX_TEXT, "Сипаттама")
        if data.get("due_date") is not None:
            changes["due_date"] = _clean_date(data["due_date"])
    if changes:
        sets = ", ".join(f"{k}=?" for k in changes) + ", updated_at=datetime('now','localtime')"
        conn.execute(f"UPDATE practice_tasks SET {sets} WHERE id=?", list(changes.values()) + [task_id])
        conn.commit()
    return _row(conn.execute("SELECT * FROM practice_tasks WHERE id=?", (task_id,)).fetchone())


def delete_task(conn, user: dict, task_id: int) -> None:
    row = _get(conn, user, task_id)
    if user["role"] == "student":
        if row["created_by"] != user["id"]:
            raise AppError(403, "Оқытушы берген тапсырманы жоюға болмайды.")
        if row["status"] == "accepted":
            raise AppError(409, "Тапсырма қабылданған, оны жоюға болмайды.")
    conn.execute("DELETE FROM practice_tasks WHERE id=?", (task_id,))
    conn.commit()
    logger.info("Практика тапсырмасы жойылды: id=%s, кім=%s", task_id, user["id"])
