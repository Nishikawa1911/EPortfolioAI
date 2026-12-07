# validation_service.py - Document Validator нәтижелерін дерекқормен байланыстыру (FastAPI-ға тәуелсіз).
# Ескі балл жүйесіне (portfolios.ai_score / teacher_score) ТИІСПЕЙДІ: compliance_score тек document_validations кестесінде.
from __future__ import annotations

import json
import logging
from typing import Dict, List, Optional

from ..database import load_system_params
from ..errors import AppError
from . import access
from .document_validator import DISCLAIMER, DocumentValidator, load_requirements

logger = logging.getLogger("eportfolio.validation")

REVIEW_STATUSES = ("agreed", "disputed")
REVIEW_LABELS = {"pending": "Оқытушы әлі тексермеді", "agreed": "Оқытушы келісті", "disputed": "Оқытушы келіспеді"}
JSON_FIELDS = ("found_sections", "missing_sections", "errors", "recommendations")


def _loads(value: str, default):
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def serialize(row, include_raw: bool = False) -> dict:
    out = {
        "id": row["id"], "portfolio_id": row["portfolio_id"],
        "compliance_score": row["compliance_score"], "status": row["status"],
        "found_sections": _loads(row["found_sections"], []),
        "missing_sections": _loads(row["missing_sections"], []),
        "errors": _loads(row["errors"], []),
        "recommendations": _loads(row["recommendations"], []),
        "summary": row["summary"],
        "topic_match": _loads(row["topic_match"], None),
        "engine": row["engine"], "is_fallback": bool(row["is_fallback"]), "error_note": row["error_note"],
        "requirements_key": row["requirements_key"], "requirements_version": row["requirements_version"],
        "created_at": row["created_at"],
        "review": {
            "status": row["review_status"], "label": REVIEW_LABELS.get(row["review_status"], ""),
            "comment": row["review_comment"], "score": row["review_score"],
            "reviewed_at": row["reviewed_at"],
        },
        "disclaimer": DISCLAIMER,
        "official": False,   # AI қорытындысы ешқашан ресми баға емес
    }
    if include_raw:
        out["raw_response"] = row["raw_response"]
    return out


def latest_row(conn, portfolio_id: int):
    return conn.execute("SELECT * FROM document_validations WHERE portfolio_id=? ORDER BY id DESC LIMIT 1",
                        (portfolio_id,)).fetchone()


def latest_for_portfolios(conn, portfolio_ids: List[int]) -> Dict[int, dict]:
    """Бірнеше жетістік үшін соңғы тексеру нәтижесі (бір сұраныспен)."""
    if not portfolio_ids:
        return {}
    marks = ",".join("?" * len(portfolio_ids))
    rows = conn.execute(
        f"SELECT * FROM document_validations WHERE id IN (SELECT MAX(id) FROM document_validations "
        f"WHERE portfolio_id IN ({marks}) GROUP BY portfolio_id)", tuple(portfolio_ids)).fetchall()
    return {r["portfolio_id"]: serialize(r) for r in rows}


def get_portfolio_for(conn, portfolio_id: int, user: dict):
    """Студент тек өзінің жетістігін, оқытушы/әкімші кез келгенін көре алады."""
    access.require_portfolio_access(conn, user, portfolio_id)   # студент - өзінікін, оқытушы - тағайындалғандарын
    return conn.execute(
        "SELECT p.*, COALESCE(a.raw_text,'') AS raw_text FROM portfolios p "
        "LEFT JOIN artifacts a ON a.portfolio_id=p.id WHERE p.id=?", (portfolio_id,)).fetchone()


def run_validation(conn, validator: DocumentValidator, portfolio_id: int, created_by: Optional[int] = None) -> dict:
    """Құжатты тексеріп, нәтижені сақтайды. Валидатор ешқашан қате лақтырмайды (fallback бар)."""
    p = conn.execute(
        "SELECT p.*, COALESCE(a.raw_text,'') AS raw_text FROM portfolios p "
        "LEFT JOIN artifacts a ON a.portfolio_id=p.id WHERE p.id=?", (portfolio_id,)).fetchone()
    if p is None:
        raise AppError(404, "Жетістік табылмады.")
    reqset = load_requirements().for_category(p["category"])
    topic = f"{p['title']}. {p['description']}".strip()
    res = validator.validate(p["raw_text"], topic, reqset)
    cur = conn.execute(
        "INSERT INTO document_validations(portfolio_id, requirements_key, requirements_version, engine, is_fallback,"
        " error_note, compliance_score, status, found_sections, missing_sections, errors, recommendations, summary,"
        " topic_match, raw_response, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (portfolio_id, res["requirements_key"], res["requirements_version"], res["engine"], int(res["is_fallback"]),
         res["error_note"], res["compliance_score"], res["status"],
         *(json.dumps(res[k], ensure_ascii=False) for k in JSON_FIELDS), res["summary"],
         json.dumps(res["topic_match"], ensure_ascii=False), res["raw_response"], created_by))
    conn.commit()
    logger.info("Validator: portfolio_id=%s engine=%s score=%s fallback=%s",
                portfolio_id, res["engine"], res["compliance_score"], res["is_fallback"])
    return serialize(conn.execute("SELECT * FROM document_validations WHERE id=?", (cur.lastrowid,)).fetchone())


def try_validate_on_upload(conn, validator, portfolio_id: int, user_id: int) -> Optional[dict]:
    """Жүктеу барысында: кез келген қате жүктеуді бұзбайды."""
    if validator is None or not load_system_params(conn)["validate_on_upload"]:   # 5-этап: әкімші баптауы
        return None
    try:
        return run_validation(conn, validator, portfolio_id, user_id)
    except Exception:
        logger.exception("Validator жүктеу кезінде сәтсіз (portfolio_id=%s); жүктеу сақталды", portfolio_id)
        return None


def student_rerun(conn, validator, portfolio_id: int, user: dict) -> dict:
    p = get_portfolio_for(conn, portfolio_id, user)
    if user["role"] == "student":
        limit = load_system_params(conn)["validator_max_runs"]
        runs = conn.execute("SELECT COUNT(*) FROM document_validations WHERE portfolio_id=?", (portfolio_id,)).fetchone()[0]
        if runs >= limit:
            raise AppError(429, f"Қайта тексеру шегі таусылды (ең көбі {limit} рет).")
    return run_validation(conn, validator, p["id"], user["id"])


def get_validation(conn, portfolio_id: int, user: dict) -> dict:
    get_portfolio_for(conn, portfolio_id, user)
    row = latest_row(conn, portfolio_id)
    count = conn.execute("SELECT COUNT(*) FROM document_validations WHERE portfolio_id=?", (portfolio_id,)).fetchone()[0]
    return {"validation": serialize(row, include_raw=user["role"] != "student") if row else None, "runs": count}


def review_validation(conn, portfolio_id: int, reviewer_id: int, status: str, comment: str, score) -> dict:
    if status not in REVIEW_STATUSES:
        raise AppError(400, "Күй 'agreed' немесе 'disputed' болуы керек.")
    if score is not None and not (0 <= score <= 100):
        raise AppError(400, "Балл 0-ден 100-ге дейін болуы керек.")
    row = latest_row(conn, portfolio_id)
    if row is None:
        raise AppError(404, "Бұл жетістік үшін тексеру нәтижесі жоқ.")
    conn.execute(
        "UPDATE document_validations SET review_status=?, review_comment=?, review_score=?, reviewed_by=?,"
        " reviewed_at=datetime('now','localtime') WHERE id=?",
        (status, (comment or "").strip(), score, reviewer_id, row["id"]))
    conn.commit()
    logger.info("Validator қорытындысы тексерілді: portfolio_id=%s reviewer=%s status=%s", portfolio_id, reviewer_id, status)
    return serialize(latest_row(conn, portfolio_id), include_raw=True)
