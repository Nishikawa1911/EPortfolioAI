# practice_service.py - өндірістік практика: профиль, күнделік, құжат мәртебелері
from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import List, Optional

from ..constants import ALL_DOC_STATUSES, STAFF_ROLES, STUDENT_DOC_STATUSES
from ..errors import AppError
from . import access

logger = logging.getLogger("eportfolio.practice")

PROFILE_DEFAULTS = {
    "specialty": "", "faculty": "", "department": "", "course": "", "grp": "", "semester": "",
    "uni_supervisor": "", "inst_id": 2, "org_name": "", "org_kind": "", "org_kind_full": "",
    "org_head": "", "org_supervisor": "", "city": "Ақтөбе", "start_date": "", "end_date": "",
    "intro_text": "", "sec_history": "", "sec_directions": "", "sec_structure": "", "sec_staff": "",
    "main_sections": "[]", "diary_part1": "", "diary_part2": "", "diary_part3": "",
    "characteristic_text": "", "dean": "",
}
PROFILE_FIELDS = frozenset(PROFILE_DEFAULTS)


def is_staff(user: dict) -> bool:
    return user["role"] in STAFF_ROLES


def working_days(start_str: str, end_str: str) -> List[str]:
    try:
        d1 = date.fromisoformat(start_str)
        d2 = date.fromisoformat(end_str)
        if d2 < d1 or (d2 - d1).days > 365:
            return []
        out = []
        cur = d1
        while cur <= d2:
            if cur.weekday() < 5:
                out.append(cur.isoformat())
            cur += timedelta(days=1)
        return out
    except ValueError:
        return []


def practice_payload(conn, student_id: int, with_extras: bool = True) -> dict:
    prof_row = conn.execute("SELECT * FROM practice_profiles WHERE user_id=?", (student_id,)).fetchone()
    profile = dict(prof_row) if prof_row else dict(PROFILE_DEFAULTS, user_id=student_id)
    try:
        parsed_main = json.loads(profile.get("main_sections") or "[]")
        if not isinstance(parsed_main, list):
            parsed_main = []
    except Exception:
        parsed_main = []

    days = working_days(profile.get("start_date", ""), profile.get("end_date", ""))
    d_rows = conn.execute(
        "SELECT work_date, entry_text, checked, teacher_comment FROM practice_diary WHERE user_id=? ORDER BY work_date",
        (student_id,),
    ).fetchall()
    diary_map = {
        r["work_date"]: {"text": r["entry_text"], "checked": bool(r["checked"]), "comment": r["teacher_comment"]}
        for r in d_rows
    }
    s_rows = conn.execute(
        "SELECT doc_no, status, teacher_comment FROM practice_doc_status WHERE user_id=?", (student_id,),
    ).fetchall()
    status_map = {str(r["doc_no"]): {"status": r["status"], "comment": r["teacher_comment"]} for r in s_rows}
    filled = sum(1 for d in days if (diary_map.get(d, {}).get("text") or "").strip())
    out = {
        "profile": profile,
        "main_sections": parsed_main,
        "working_days": days,
        "diary": diary_map,
        "doc_statuses": status_map,
        "progress": {"filled": filled, "total": len(days)},
    }
    if with_extras:  # 6-этап: серверде сақталған файлдар, бос өрістер (сервер есептейді), тапсырмалар
        from . import practice_docs, practice_tasks
        out["doc_files"] = practice_docs.files_summary(conn, student_id)
        out["missing_fields"] = {str(k): v for k, v in
                                 practice_docs.missing_fields(practice_docs.build_ctx(conn, student_id)).items()}
        out["tasks"] = practice_tasks.list_for(conn, student_id)
    return out


# 8-этап: профиль өрістерін тексеру (қате күн / ұзын мәтін / бүлінген JSON дерекқорға түспейді)
MAX_SHORT, MAX_LONG = 300, 20000
LONG_FIELDS = {"intro_text", "sec_history", "sec_directions", "sec_structure", "sec_staff", "main_sections",
               "diary_part1", "diary_part2", "diary_part3", "characteristic_text"}
DATE_FIELDS = ("start_date", "end_date")


def _valid_iso(value: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def validate_profile(raw: dict) -> dict:
    clean = {}
    for key, value in raw.items():
        if key not in PROFILE_FIELDS:
            continue
        if key == "inst_id":
            try:
                clean[key] = int(value)
            except (TypeError, ValueError):
                raise AppError(400, "Мекеме үлгісінің нөмірі қате.")
            continue
        value = "" if value is None else str(value)
        limit = MAX_LONG if key in LONG_FIELDS else MAX_SHORT
        if len(value) > limit:
            raise AppError(400, f"«{key}» өрісі тым ұзын (ең көбі {limit} таңба).")
        clean[key] = value.strip() if key not in LONG_FIELDS else value
    for key in DATE_FIELDS:
        if clean.get(key) and not _valid_iso(clean[key]):
            raise AppError(400, "Практика күні қате (ЖЖЖЖ-АА-КК пішімінде нақты күн болуы керек).")
    if clean.get("start_date") and clean.get("end_date"):
        d1, d2 = date.fromisoformat(clean["start_date"]), date.fromisoformat(clean["end_date"])
        if d2 < d1:
            raise AppError(400, "Практиканың аяқталу күні басталу күнінен бұрын болмауы керек.")
        if (d2 - d1).days > 365:
            raise AppError(400, "Практика мерзімі 1 жылдан аспауы керек.")
    if "main_sections" in clean:
        # 1-5 этаптардағы мінез-құлық сақталды: бүлінген JSON бос тізім ретінде сақталады (дерекқорға қоқыс түспейді)
        try:
            parsed = json.loads(clean["main_sections"] or "[]")
        except ValueError:
            logger.warning("Практика: бүлінген main_sections бос тізімге ауыстырылды")
            parsed = []
            clean["main_sections"] = "[]"
        if not isinstance(parsed, list) or not all(isinstance(x, dict) for x in parsed):
            clean["main_sections"] = "[]"
        elif len(parsed) > 100:
            raise AppError(400, "Негізгі бөлімдер саны тым көп (ең көбі 100).")
    return clean


def save_profile(conn, user_id: int, raw: dict) -> dict:
    raw = validate_profile(raw)
    cols = [c for c in raw.keys() if c in PROFILE_FIELDS]  # тек белгілі бағандар SQL-ге түседі
    if not cols:   # 8-этап: бос сұраныс SQL қатесіне (500) әкелмесін
        return practice_payload(conn, user_id)
    placeholders = ", ".join(["?"] * (len(cols) + 1))
    updates = ", ".join([f"{c}=excluded.{c}" for c in cols]) + ", updated_at=datetime('now','localtime')"
    conn.execute(
        f"INSERT INTO practice_profiles(user_id, {', '.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT(user_id) DO UPDATE SET {updates}",
        [user_id] + [raw[c] for c in cols],
    )
    conn.commit()
    return practice_payload(conn, user_id)


def resolve_target(conn, user: dict, student_id: Optional[int]) -> int:
    """Студент тек өз деректерін өзгертеді; оқытушы / әкімші student_id арқылы студентті таңдайды."""
    if user["role"] == "student":
        return user["id"]
    if student_id is None:
        raise AppError(400, "Студентті көрсетіңіз (student_id).")
    # 2-этап: жоқ id FK қатесіне (500) емес, түсінікті 404-ке айналады
    if conn.execute("SELECT 1 FROM users WHERE id=? AND role='student'", (student_id,)).fetchone() is None:
        raise AppError(404, "Студент табылмады.")
    access.require_student_access(conn, user, student_id)   # 4-этап: оқытушы тек өз студенттерімен
    return student_id


def save_diary_entry(conn, user: dict, work_date: str, entry_text, checked, teacher_comment,
                     student_id: Optional[int]) -> None:
    staff = is_staff(user)
    target = resolve_target(conn, user, student_id)
    if not _valid_iso(work_date or ""):   # 8-этап: 2026-02-30 сияқты жоқ күндер де қабылданбайды
        raise AppError(400, "Күн форматы қате (ЖЖЖЖ-АА-КК).")
    if entry_text is not None and len(entry_text) > MAX_LONG:
        raise AppError(400, f"Күнделік жазбасы тым ұзын (ең көбі {MAX_LONG} таңба).")
    if teacher_comment is not None and len(teacher_comment) > 2000:
        raise AppError(400, "Пікір тым ұзын (ең көбі 2000 таңба).")
    existing = conn.execute(
        "SELECT entry_text, checked, teacher_comment FROM practice_diary WHERE user_id=? AND work_date=?",
        (target, work_date),
    ).fetchone()
    text_val = existing["entry_text"] if existing else ""
    checked_val = existing["checked"] if existing else 0
    comment_val = existing["teacher_comment"] if existing else ""
    if not staff and entry_text is not None:
        text_val = entry_text
    if staff:  # «тексерді» белгісі мен пікірді тек оқытушы қоя алады
        if checked is not None:
            checked_val = int(checked)
        if teacher_comment is not None:
            comment_val = teacher_comment
    conn.execute(
        "INSERT INTO practice_diary(user_id, work_date, entry_text, checked, teacher_comment) VALUES (?,?,?,?,?) "
        "ON CONFLICT(user_id, work_date) DO UPDATE SET entry_text=excluded.entry_text, checked=excluded.checked, "
        "teacher_comment=excluded.teacher_comment",
        (target, work_date, text_val, checked_val, comment_val),
    )
    conn.commit()


def save_doc_status(conn, user: dict, doc_no: int, status: str, teacher_comment: str,
                    student_id: Optional[int]) -> None:
    if doc_no < 1 or doc_no > 12:
        raise AppError(400, "Құжат нөмірі 1 мен 12 аралығында болуы керек.")
    staff = is_staff(user)
    allowed = ALL_DOC_STATUSES if staff else STUDENT_DOC_STATUSES
    if status not in allowed:
        if status in ALL_DOC_STATUSES:
            raise AppError(403, "Бұл мәртебені қоюға рұқсатыңыз жоқ.")
        raise AppError(400, "Белгісіз мәртебе.")
    target = resolve_target(conn, user, student_id)
    comment = (teacher_comment or "").strip()[:2000] if staff else ""
    if not staff:  # студент өз жіберуінде оқытушы пікірін өшіріп жібермесін
        row = conn.execute("SELECT status, teacher_comment FROM practice_doc_status WHERE user_id=? AND doc_no=?",
                           (target, doc_no)).fetchone()
        if row is not None and row["status"] == "accepted":   # 8-этап: оқытушы шешімін студент қайтара алмайды
            raise AppError(409, "Құжат оқытушымен қабылданған, оның мәртебесін өзгертуге болмайды.")
        comment = row["teacher_comment"] if row else ""
    conn.execute(
        "INSERT INTO practice_doc_status(user_id, doc_no, status, teacher_comment) VALUES (?,?,?,?) "
        "ON CONFLICT(user_id, doc_no) DO UPDATE SET status=excluded.status, teacher_comment=excluded.teacher_comment, "
        "updated_at=datetime('now','localtime')",
        (target, doc_no, status, comment),
    )
    conn.commit()
    logger.info("Практика құжат мәртебесі: student_id=%s, құжат=%s, мәртебе=%s, кім=%s", target, doc_no, status, user["id"])


def teacher_view(conn, student_id: int, user: Optional[dict] = None) -> dict:
    from .auth_service import public_user
    from .portfolio_service import get_student
    s = get_student(conn, student_id)
    if user is not None:
        access.require_student_access(conn, user, student_id)
    payload = practice_payload(conn, student_id)
    payload["student"] = public_user(dict(s))
    return payload
