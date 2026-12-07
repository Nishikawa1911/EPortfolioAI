# admin_service.py - бағалау салмақтарын басқару және қайта есептеу
from __future__ import annotations

import logging

import json
import re
import sqlite3
from pathlib import Path
from typing import List, Optional

from ..config import get_settings
from ..constants import ROLES
from ..database import SYSTEM_PARAM_KEYS, load_system_params, read_setting, write_setting
from ..errors import AppError
from ..security import hash_password
from .ai_evaluator import PortfolioAIEvaluator

logger = logging.getLogger("eportfolio.admin")


def validate_weights(raw: dict) -> dict:
    weights = {k: round(float(v), 4) for k, v in raw.items()}
    if any(v < 0 or v > 1 for v in weights.values()):
        raise AppError(400, "Коэффициенттер 0 мен 1 аралығында болуы керек.")
    if sum(weights.values()) <= 0:      # 5-этап: барлығы 0 болса, барлық балл 0-ге айналады
        raise AppError(400, "Кемінде бір санаттың салмағы 0-ден үлкен болуы керек.")
    return weights


def recompute_scores(conn, evaluator: PortfolioAIEvaluator, commit: bool = True) -> int:
    """Барлық AI баллдарын ағымдағы салмақ/параметрлермен қайта есептеу.
    Gemini сақтаған quality_factor ескеріледі; оқытушы бағасы (teacher_score), бекітілген ресми балл
    (approved_score) және күй өзгермейді. 5-этап: ai_evaluations ішінде тек СОҢҒЫ бағалау жаңартылады -
    қайта жіберуге дейінгі бағалаулар тарихы сақталады."""
    n = 0
    for r in conn.execute("SELECT id, category, level, completeness, quality_factor FROM portfolios").fetchall():
        new_score = evaluator.compute_score(r["category"], r["level"], r["completeness"], r["quality_factor"])
        conn.execute("UPDATE portfolios SET ai_score=? WHERE id=?", (new_score, r["id"]))
        conn.execute("UPDATE ai_evaluations SET score=? WHERE id=(SELECT MAX(id) FROM ai_evaluations WHERE portfolio_id=?)",
                     (new_score, r["id"]))
        n += 1
    if commit:
        conn.commit()
    return n


def apply_weights(conn, evaluator: PortfolioAIEvaluator, raw: dict, admin_id: int) -> dict:
    """5-этап: салмақты сақтау, тарихқа жазу және қайта есептеу - бір транзакция. Қате болса бәрі кері қайтады,
    жадтағы салмақтар да бұрынғы күйіне оралады."""
    weights = validate_weights(raw)
    old = dict(evaluator.category_weights)
    try:
        evaluator.category_weights = weights
        write_setting(conn, "weights", weights, admin_id)
        n = recompute_scores(conn, evaluator, commit=False)
        conn.commit()
    except Exception:
        conn.rollback()
        evaluator.category_weights = old
        logger.exception("Салмақтарды сақтау сәтсіз (әкімші id=%s); өзгерістер кері қайтарылды", admin_id)
        raise
    logger.info("Салмақтар жаңартылды (әкімші id=%s): %s; қайта есептелген жазба: %s", admin_id, weights, n)
    return weights


# ------------------------------------------------------------------ AI бағалау параметрлері
def validate_ai_params(raw: dict) -> dict:
    try:
        mult = {k: round(float(v), 3) for k, v in raw["level_multipliers"].items()}
        step, bmax = round(float(raw["bonus_step"]), 3), round(float(raw["bonus_max"]), 3)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise AppError(400, "AI параметрлері дұрыс емес форматта.")
    from ..database import DEFAULT_AI_PARAMS
    if set(mult) != set(DEFAULT_AI_PARAMS["level_multipliers"]):
        raise AppError(400, "Деңгей коэффициенттері: university, regional, republican, international болуы керек.")
    if any(v < 0.1 or v > 5 for v in mult.values()):
        raise AppError(400, "Деңгей коэффициенті 0.1 мен 5 аралығында болуы керек.")
    if not (0 <= step <= 50) or not (0 <= bmax <= 100):
        raise AppError(400, "Бонус параметрлері шектен тыс (қадам 0-50, максимум 0-100).")
    return {"level_multipliers": mult, "bonus_step": step, "bonus_max": bmax}


def _current_ai_params(evaluator: PortfolioAIEvaluator) -> dict:
    return {"level_multipliers": dict(evaluator.level_multipliers),
            "bonus_step": PortfolioAIEvaluator.bonus_step, "bonus_max": PortfolioAIEvaluator.bonus_max}


def apply_ai_params(conn, evaluator: PortfolioAIEvaluator, raw: dict, admin_id: int) -> dict:
    from ..state import apply_ai_params as _apply
    params = validate_ai_params(raw)
    old = _current_ai_params(evaluator)
    try:
        _apply(evaluator, params)
        write_setting(conn, "ai_params", params, admin_id)
        n = recompute_scores(conn, evaluator, commit=False)
        conn.commit()
    except Exception:
        conn.rollback()
        _apply(evaluator, old)
        logger.exception("AI параметрлерін сақтау сәтсіз (әкімші id=%s); өзгерістер кері қайтарылды", admin_id)
        raise
    logger.info("AI параметрлері жаңартылды (әкімші id=%s): %s; қайта есептелген жазба: %s", admin_id, params, n)
    return params


# ------------------------------------------------------------------ 5-этап: жүйе параметрлері (Validator)
def validate_system_params(raw: dict) -> dict:
    out = {}
    if raw.get("validate_on_upload") is not None:
        out["validate_on_upload"] = bool(raw["validate_on_upload"])
    if raw.get("validator_max_runs") is not None:
        try:
            v = int(raw["validator_max_runs"])
        except (TypeError, ValueError):
            raise AppError(400, "Қайта тексеру шегі бүтін сан болуы керек.")
        if not 1 <= v <= 50:
            raise AppError(400, "Қайта тексеру шегі 1 мен 50 аралығында болуы керек.")
        out["validator_max_runs"] = v
    if not out:
        raise AppError(400, "Өзгертілетін параметр көрсетілмеген.")
    return out


def apply_system_params(conn, raw: dict, admin_id: int) -> dict:
    changes = validate_system_params(raw)
    saved = read_setting(conn, "system_params")
    merged = {k: v for k, v in (saved or {}).items() if k in SYSTEM_PARAM_KEYS} if isinstance(saved, dict) else {}
    merged.update(changes)
    write_setting(conn, "system_params", merged, admin_id)
    conn.commit()
    logger.info("Жүйе параметрлері жаңартылды (әкімші id=%s): %s", admin_id, merged)
    return load_system_params(conn)


def reset_system_params(conn, admin_id: int) -> dict:
    """Әкімші баптауын өшіріп, .env мәндеріне қайтару."""
    if read_setting(conn, "system_params") is not None:
        write_setting(conn, "system_params", {}, admin_id)
        conn.commit()
    return load_system_params(conn)


def settings_history(conn, key: str = "", limit: int = 100) -> List[dict]:
    limit = max(1, min(int(limit), 500))
    sql, args = ("SELECT h.*, COALESCE(u.full_name,'') AS changed_by_name FROM settings_history h "
                 "LEFT JOIN users u ON u.id=h.changed_by"), []
    if key:
        if key not in ("weights", "ai_params", "system_params"):
            raise AppError(400, "Белгісіз баптау.")
        sql += " WHERE h.key=?"; args.append(key)
    rows = conn.execute(sql + " ORDER BY h.id DESC LIMIT ?", (*args, limit)).fetchall()

    def parse(v):
        try:
            return json.loads(v) if v else None
        except ValueError:
            return v
    return [{"id": r["id"], "key": r["key"], "old": parse(r["old_value"]), "new": parse(r["new_value"]),
             "changed_by": r["changed_by"], "changed_by_name": r["changed_by_name"], "created_at": r["created_at"]}
            for r in rows]


def ai_settings_view(evaluator: PortfolioAIEvaluator) -> dict:
    import os
    sp = load_system_params()
    return {
        "weights": evaluator.category_weights,
        "level_multipliers": evaluator.level_multipliers,
        "bonus_step": PortfolioAIEvaluator.bonus_step,
        "bonus_max": PortfolioAIEvaluator.bonus_max,
        "quality_factor_range": [0.2, 1.3],
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),   # кілттің өзі ешқашан қайтарылмайды
        "gemini_model": evaluator.model_name,
        "validate_on_upload": sp["validate_on_upload"],
        "validator_max_runs": sp["validator_max_runs"],
    }


# ------------------------------------------------------------------ пайдаланушылар
def admin_user_view(row) -> dict:
    return {"id": row["id"], "full_name": row["full_name"], "email": row["email"], "role": row["role"],
            "group_name": row["group_name"], "is_active": bool(row["is_active"])}


def list_users(conn, role: str = "", q: str = "") -> List[dict]:
    sql, args = "SELECT * FROM users WHERE 1=1", []
    if role:
        if role not in ROLES:
            raise AppError(400, "Белгісіз рөл.")
        sql += " AND role=?"; args.append(role)
    users = [admin_user_view(r) for r in conn.execute(sql + " ORDER BY role, full_name", args)]
    if q.strip():   # SQLite LOWER() тек ASCII-ді қамтиды, сондықтан қазақ әріптері үшін Python-да іздейміз
        needle = q.strip().casefold()
        users = [u for u in users if needle in f"{u['full_name']} {u['email']} {u['group_name']}".casefold()]
    counts = {r[0]: r[1] for r in conn.execute("SELECT teacher_id, COUNT(*) FROM teacher_students GROUP BY teacher_id")}
    owners = {r[0]: r[1] for r in conn.execute("SELECT student_id, COUNT(*) FROM teacher_students GROUP BY student_id")}
    for u in users:
        if u["role"] == "teacher":
            u["student_count"] = counts.get(u["id"], 0)
        if u["role"] == "student":
            u["teacher_count"] = owners.get(u["id"], 0)
    return users


def _get_user(conn, user_id: int):
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if row is None:
        raise AppError(404, "Пайдаланушы табылмады.")
    return row


def _active_admin_count(conn, excluding: Optional[int] = None) -> int:
    sql, args = "SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1", []
    if excluding is not None:
        sql += " AND id<>?"; args.append(excluding)
    return conn.execute(sql, args).fetchone()[0]


def create_user(conn, admin_id: int, full_name: str, email: str, password: str, role: str,
                group_name: str = "") -> dict:
    name, email = full_name.strip(), email.strip().lower()
    if role not in ROLES:
        raise AppError(400, "Белгісіз рөл.")
    if len(name) < 3 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(password) < 6:
        raise AppError(400, "Деректерді дұрыс толтырыңыз (құпиясөз кемінде 6 таңба).")
    try:
        cur = conn.execute("INSERT INTO users(full_name, email, password_hash, role, group_name) VALUES (?,?,?,?,?)",
                           (name, email, hash_password(password), role, group_name.strip()))
        conn.commit()
    except sqlite3.IntegrityError:
        raise AppError(409, "Бұл пошта бұрын тіркелген.")
    logger.info("Әкімші id=%s жаңа пайдаланушы қосты: id=%s, рөл=%s", admin_id, cur.lastrowid, role)
    return admin_user_view(_get_user(conn, cur.lastrowid))


def update_user(conn, admin_id: int, user_id: int, full_name: Optional[str] = None, role: Optional[str] = None,
                group_name: Optional[str] = None, is_active: Optional[bool] = None,
                password: Optional[str] = None, email: Optional[str] = None) -> dict:
    row = _get_user(conn, user_id)
    new_role = role if role is not None else row["role"]
    new_active = int(is_active) if is_active is not None else row["is_active"]
    if new_role not in ROLES:
        raise AppError(400, "Белгісіз рөл.")
    if user_id == admin_id and (new_role != "admin" or not new_active):
        raise AppError(400, "Өзіңіздің рөліңізді өзгертуге немесе өзіңізді бұғаттауға болмайды.")
    if row["role"] == "admin" and (new_role != "admin" or not new_active) and _active_admin_count(conn, user_id) == 0:
        raise AppError(400, "Жүйеде кемінде бір белсенді әкімші қалуы керек.")
    if full_name is not None and len(full_name.strip()) < 3:
        raise AppError(400, "Аты-жөні кемінде 3 таңба болуы керек.")
    if password is not None and len(password) < 6:
        raise AppError(400, "Құпиясөз кемінде 6 таңба болуы керек.")
    new_email = row["email"]
    if email is not None:                       # 5-этап: поштаны өзгерту
        new_email = email.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", new_email):
            raise AppError(400, "Пошта форматы қате.")
        if conn.execute("SELECT 1 FROM users WHERE email=? AND id<>?", (new_email, user_id)).fetchone():
            raise AppError(409, "Бұл пошта басқа пайдаланушыда тіркелген.")
    conn.execute("UPDATE users SET full_name=?, email=?, role=?, group_name=?, is_active=? WHERE id=?", (
        full_name.strip() if full_name is not None else row["full_name"], new_email, new_role,
        group_name.strip() if group_name is not None else row["group_name"], new_active, user_id))
    if password:
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), user_id))
    if row["role"] != new_role:      # рөл өзгерсе, ескі байлаулар күшін жояды
        conn.execute("DELETE FROM teacher_students WHERE teacher_id=? OR student_id=?", (user_id, user_id))
    conn.commit()
    logger.info("Әкімші id=%s пайдаланушыны өзгертті: id=%s рөл=%s белсенді=%s пароль_ауыстырылды=%s пошта_өзгерді=%s",
                admin_id, user_id, new_role, bool(new_active), bool(password), new_email != row["email"])
    return admin_user_view(_get_user(conn, user_id))


# ------------------------------------------------------------------ оқытушы-студент байлауы
def get_assignments(conn, teacher_id: int) -> dict:
    t = _get_user(conn, teacher_id)
    if t["role"] != "teacher":
        raise AppError(400, "Бұл пайдаланушы оқытушы емес.")
    assigned = {r[0] for r in conn.execute("SELECT student_id FROM teacher_students WHERE teacher_id=?", (teacher_id,))}
    students = [{"id": r["id"], "full_name": r["full_name"], "group_name": r["group_name"],
                 "assigned": r["id"] in assigned, "is_active": bool(r["is_active"])}
                for r in conn.execute("SELECT * FROM users WHERE role='student' ORDER BY group_name, full_name")]
    return {"teacher": admin_user_view(t), "students": students}


def set_assignments(conn, admin_id: int, teacher_id: int, student_ids: List[int]) -> dict:
    t = _get_user(conn, teacher_id)
    if t["role"] != "teacher":
        raise AppError(400, "Бұл пайдаланушы оқытушы емес.")
    ids = sorted(set(int(i) for i in student_ids))
    if ids:
        marks = ",".join("?" * len(ids))
        found = conn.execute(f"SELECT COUNT(*) FROM users WHERE role='student' AND id IN ({marks})", ids).fetchone()[0]
        if found != len(ids):
            raise AppError(400, "Тізімде студент емес немесе жоқ пайдаланушы бар.")
    conn.execute("DELETE FROM teacher_students WHERE teacher_id=?", (teacher_id,))
    conn.executemany("INSERT INTO teacher_students(teacher_id, student_id) VALUES (?,?)", [(teacher_id, i) for i in ids])
    conn.commit()
    logger.info("Әкімші id=%s оқытушы id=%s үшін %s студент тағайындады", admin_id, teacher_id, len(ids))
    return get_assignments(conn, teacher_id)


# ------------------------------------------------------------------ статистика
def system_stats(conn) -> dict:
    def grp(sql):
        return {str(r[0]): r[1] for r in conn.execute(sql)}
    one = lambda sql: conn.execute(sql).fetchone()[0]
    val_n = one("SELECT COUNT(*) FROM document_validations")
    return {
        "users": {"by_role": grp("SELECT role, COUNT(*) FROM users GROUP BY role"),
                  "blocked": one("SELECT COUNT(*) FROM users WHERE is_active=0"), "total": one("SELECT COUNT(*) FROM users")},
        "portfolios": {
            "total": one("SELECT COUNT(*) FROM portfolios"),
            "by_status": grp("SELECT status, COUNT(*) FROM portfolios GROUP BY status"),
            "by_category": grp("SELECT category, COUNT(*) FROM portfolios GROUP BY category"),
            "by_level": grp("SELECT level, COUNT(*) FROM portfolios GROUP BY level"),
            "avg_ai_score": round(one("SELECT COALESCE(AVG(ai_score),0) FROM portfolios"), 2),
            "by_engine": grp("SELECT COALESCE(NULLIF(engine,''),'белгісіз'), COUNT(*) FROM ai_evaluations GROUP BY 1"),
        },
        "validator": {
            "total_runs": val_n,
            "fallback_runs": one("SELECT COUNT(*) FROM document_validations WHERE is_fallback=1"),
            "avg_compliance": round(one("SELECT COALESCE(AVG(compliance_score),0) FROM document_validations"), 1),
            "teacher_review": grp("SELECT review_status, COUNT(*) FROM document_validations GROUP BY review_status"),
        },
        "practice": {"doc_statuses": grp("SELECT status, COUNT(*) FROM practice_doc_status GROUP BY status"),
                     "profiles": one("SELECT COUNT(*) FROM practice_profiles")},
        "assignments": {
            "pairs": one("SELECT COUNT(*) FROM teacher_students"),
            "unassigned_students": one("SELECT COUNT(*) FROM users u WHERE u.role='student' AND "
                                       "NOT EXISTS (SELECT 1 FROM teacher_students t WHERE t.student_id=u.id)"),
        },
        "teacher_load": teacher_load(conn),     # 5-этап
    }


def teacher_load(conn) -> List[dict]:
    """Әр оқытушы: студент саны, тексеру күтетін жетістіктер, қаралмаған Validator нәтижелері, практика құжаттары."""
    out = []
    for t in conn.execute("SELECT id, full_name, is_active FROM users WHERE role='teacher' ORDER BY full_name"):
        args = (t["id"],)
        sub = "SELECT student_id FROM teacher_students WHERE teacher_id=?"
        out.append({
            "id": t["id"], "full_name": t["full_name"], "is_active": bool(t["is_active"]),
            "students": conn.execute(f"SELECT COUNT(*) FROM ({sub})", args).fetchone()[0],
            "pending_items": conn.execute(
                f"SELECT COUNT(*) FROM portfolios WHERE status='pending' AND user_id IN ({sub})", args).fetchone()[0],
            "validation_pending": conn.execute(
                "SELECT COUNT(*) FROM portfolios p JOIN document_validations v ON v.id="
                "(SELECT MAX(id) FROM document_validations WHERE portfolio_id=p.id) "
                f"WHERE v.review_status='pending' AND p.status<>'rejected' AND p.user_id IN ({sub})", args).fetchone()[0],
            "practice_submitted": conn.execute(
                f"SELECT COUNT(*) FROM practice_doc_status WHERE status='submitted' AND user_id IN ({sub})",
                args).fetchone()[0],
        })
    return out


# ------------------------------------------------------------------ жүйе журналы
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
TAIL_BYTES = 1_000_000


def read_logs(lines: int = 200, level: str = "", q: str = "") -> dict:
    lines = max(1, min(int(lines), 1000))
    level = level.strip().upper()
    if level and level not in LOG_LEVELS:
        raise AppError(400, "Белгісіз деңгей.")
    path: Path = get_settings().log_dir / "app.log"
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            f.seek(max(0, size - TAIL_BYTES))
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return {"lines": [], "file": "app.log", "available": False}
    rows = raw.splitlines()[1:] if size > TAIL_BYTES else raw.splitlines()
    if level:
        rows = [r for r in rows if f" {level} " in r[:40]]
    if q.strip():
        needle = q.strip().lower()
        rows = [r for r in rows if needle in r.lower()]
    return {"lines": rows[-lines:], "file": "app.log", "available": True}
