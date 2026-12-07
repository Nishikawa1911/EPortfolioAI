# portfolio_service.py - жетістіктер: жүктеу, рейтинг, ұсыныстар, оқытушы тексеруі, есеп
from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path
from typing import List

from ..config import get_settings
from ..constants import CATEGORY_NAMES, LEVEL_NAMES
from ..errors import AppError
from . import extractor
from .ai_evaluator import PortfolioAIEvaluator

logger = logging.getLogger("eportfolio.portfolio")

PORTFOLIO_SELECT = (
    "SELECT p.*, COALESCE(a.file_name,'') AS file_name FROM portfolios p "
    "LEFT JOIN artifacts a ON a.portfolio_id = p.id "
)


# ------------------------------------------------------------------ есептеулер
def effective_score(row) -> float:
    """Қорытынды балл: қабылданбаса 0; мақұлданса - мақұлдау сәтінде бекітілген ресми балл (5-этап, Б нұсқасы);
    әйтпесе оқытушы бағасы, ол жоқ болса AI балл."""
    if row["status"] == "rejected":
        return 0.0
    if row["status"] == "confirmed" and "approved_score" in row.keys() and row["approved_score"] is not None:
        return row["approved_score"]
    return row["teacher_score"] if row["teacher_score"] is not None else row["ai_score"]


def serialize(row) -> dict:
    keys = row.keys()
    return {
        "id": row["id"],
        "title": row["title"],
        "category": row["category"],
        "category_name": CATEGORY_NAMES.get(row["category"], row["category"]),
        "level": row["level"],
        "level_name": LEVEL_NAMES.get(row["level"], row["level"]),
        "completeness": row["completeness"],
        "ai_score": row["ai_score"],
        "teacher_score": row["teacher_score"],
        "approved_score": row["approved_score"] if "approved_score" in keys else None,
        "score": effective_score(row),
        "status": row["status"],
        "teacher_comment": row["teacher_comment"],
        "file_name": row["file_name"] if "file_name" in keys else "",
        "created_at": row["created_at"],
    }


def student_items(conn, user_id: int) -> list:
    return conn.execute(PORTFOLIO_SELECT + "WHERE p.user_id = ? ORDER BY p.id DESC", (user_id,)).fetchall()


def total_rating(rows) -> float:
    valid = [r for r in rows if r["status"] != "rejected"]
    base = sum(effective_score(r) for r in valid)
    bonus = PortfolioAIEvaluator.diversity_bonus(r["category"] for r in valid)
    return round(base + bonus, 2)


def generate_ai_recommendations(rows) -> List[str]:
    valid = [r for r in rows if r["status"] != "rejected"]
    categories = {r["category"] for r in valid}
    levels = {r["level"] for r in valid}
    recs = []
    if "science" not in categories:
        recs.append("Ғылыми бағытты күшейту үшін республикалық конференцияға мақала жариялау ұсынылады.")
    if "olympiad" not in categories:
        recs.append("Алгоритмдік дағдыларды дамыту үшін пәндік олимпиада немесе хакатонға қатысыңыз.")
    if "project" not in categories:
        recs.append("Практикалық портфолионы толықтыру үшін GitHub желісіне меншікті IT-жоба жүктеңіз.")
    if "social" not in categories:
        recs.append("Қоғамдық белсенділікті арттыру үшін волонтерлік іс-шараларға қатысып, алғыс хат алыңыз.")
    if valid and not (levels & {"republican", "international"}):
        recs.append("Рейтингті арттыру үшін республикалық немесе халықаралық деңгейдегі іс-шараларға қатысыңыз.")
    if not recs:
        recs.append("Барлық бағыттар теңгерімді дамыған. Халықаралық деңгейдегі гранттарға өтінім беруге болады.")
    return recs


def _validation_pending_by_student(conn) -> dict:
    """Әр студент үшін: соңғы Validator нәтижесін оқытушы әлі қарамаған (қабылданбаған емес) жетістіктер саны."""
    rows = conn.execute(
        "SELECT p.user_id, COUNT(*) FROM portfolios p JOIN document_validations v ON v.id = "
        "(SELECT MAX(id) FROM document_validations WHERE portfolio_id=p.id) "
        "WHERE v.review_status='pending' AND p.status<>'rejected' GROUP BY p.user_id").fetchall()
    return {r[0]: r[1] for r in rows}


def all_student_totals(conn) -> list:
    """5-этап: студент саны көп болғанда да бір сұраныспен (бұрын әр студентке жеке сұраныс болатын)."""
    students = conn.execute("SELECT * FROM users WHERE role='student'").fetchall()
    by_user: dict = {}
    for r in conn.execute("SELECT * FROM portfolios ORDER BY id DESC").fetchall():
        by_user.setdefault(r["user_id"], []).append(r)
    val_pending = _validation_pending_by_student(conn)
    result = []
    for s in students:
        rows = by_user.get(s["id"], [])
        pending = sum(1 for r in rows if r["status"] == "pending")
        revision = sum(1 for r in rows if r["status"] == "revision")
        result.append({
            "id": s["id"], "full_name": s["full_name"], "group_name": s["group_name"],
            "email": s["email"], "rating": total_rating(rows), "count": len(rows),
            "pending": pending,
            "revision": revision,                                  # студент түзетуін күтуде
            "validation_pending": val_pending.get(s["id"], 0),     # оқытушы Validator нәтижесін әлі қарамаған
            "is_active": bool(s["is_active"]) if "is_active" in s.keys() else True,
        })
    result.sort(key=lambda x: x["rating"], reverse=True)
    for i, item in enumerate(result, start=1):
        item["rank"] = i
    return result


def summary_for(conn, user_id: int) -> dict:
    rows = student_items(conn, user_id)
    totals = all_student_totals(conn)
    rank = next((t["rank"] for t in totals if t["id"] == user_id), None)
    from . import validation_service
    validations = validation_service.latest_for_portfolios(conn, [r["id"] for r in rows])
    items = [serialize(r) for r in rows]
    for it in items:
        it["validation"] = validations.get(it["id"])
    return {
        "total_rating": total_rating(rows),
        "artifact_count": len(rows),
        "rank": rank,
        "students_total": len(totals),
        "items": items,
        "recommendations": generate_ai_recommendations(rows),
    }


def filter_students_by_group(totals: list, group: str, allowed_ids=None) -> list:
    """allowed_ids берілсе (оқытушы), тек сол студенттер қалады; None - сүзу жоқ (әкімші)."""
    if allowed_ids is not None:
        totals = [t for t in totals if t["id"] in allowed_ids]
    if not group.strip():
        return totals
    g = group.strip().lower()
    return [t for t in totals if g in t["group_name"].lower()]


def get_student(conn, student_id: int):
    s = conn.execute("SELECT * FROM users WHERE id=? AND role='student'", (student_id,)).fetchone()
    if s is None:
        raise AppError(404, "Студент табылмады.")
    return s


# ------------------------------------------------------------------ жүктеу
def create_portfolio_item(conn, evaluator: PortfolioAIEvaluator, user_id: int, title: str,
                          description_text: str, original_name: str, content: bytes, validator=None) -> dict:
    """Тексеру -> мәтін алу -> AI талдау -> файл және дерекқорға сақтау. 1-нұсқамен бірдей жауап қайтарады."""
    if not content:
        raise AppError(400, "Жүктелген файл бос.")
    if len(content) > extractor.MAX_SIZE:
        raise AppError(413, "Файл көлемі 10 МБ-тан аспауы керек.")

    original_name = original_name or "file"
    ext = Path(original_name).suffix.lower()
    if ext not in extractor.ALLOWED_EXT or not extractor.signature_ok(ext, content):
        raise AppError(415, "Рұқсат етілмеген файл форматы. Тек PDF, DOCX, TXT, JPG, PNG қабылданады.")

    title = title.strip()
    if not title:
        raise AppError(400, "Жетістік атауын енгізіңіз.")
    if len(title) > 300 or len(description_text or "") > 5000:   # 8-этап
        raise AppError(400, "Атау 300, сипаттама 5000 таңбадан аспауы керек.")

    f_hash = evaluator.compute_file_hash(content)
    if conn.execute("SELECT 1 FROM artifacts WHERE hash = ?", (f_hash,)).fetchone():
        raise AppError(409, "Бұл құжат жүйеге бұрын жүктелген (дубликат).")

    raw_text = extractor.extract_text(ext, content)
    analysis = evaluator.classify_and_score(f"{title} {description_text} {raw_text}")

    upload_dir = get_settings().upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^\w.\-]", "_", original_name)
    path = upload_dir / f"{f_hash[:16]}_{safe_name}"
    path.write_bytes(content)

    try:
        cur = conn.execute(
            "INSERT INTO portfolios(user_id, title, description, category, level, completeness, ai_score, quality_factor) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (user_id, title, description_text.strip(), analysis["category"], analysis["level"],
             analysis["completeness"], analysis["ai_score"], analysis.get("quality_factor", 1.0)),
        )
        pid = cur.lastrowid
        conn.execute(
            "INSERT INTO artifacts(portfolio_id, file_name, file_path, raw_text, hash) VALUES (?,?,?,?,?)",
            (pid, original_name, str(path), raw_text[:20000], f_hash),
        )
        ai_feedback = analysis.get("feedback") or f"Санат: {analysis['category']}; деңгей: {analysis['level']}"
        conn.execute(
            "INSERT INTO ai_evaluations(portfolio_id, score, confidence, feedback, engine) VALUES (?,?,?,?,?)",
            (pid, analysis["ai_score"], analysis["confidence"], ai_feedback, analysis.get("engine", "")),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        path.unlink(missing_ok=True)
        raise AppError(409, "Бұл құжат жүйеге бұрын жүктелген (дубликат).")
    except Exception:
        conn.rollback()
        path.unlink(missing_ok=True)
        logger.exception("Жетістікті сақтау қатесі (user_id=%s)", user_id)
        raise

    logger.info("Жетістік жүктелді: user_id=%s, portfolio_id=%s, engine=%s, балл=%s",
                user_id, pid, analysis.get("engine"), analysis["ai_score"])
    # Document Validator: бөлек модуль, ескі балға әсер етпейді; қатесі жүктеуді бұзбайды
    from . import validation_service
    validation = validation_service.try_validate_on_upload(conn, validator, pid, user_id)
    summary = summary_for(conn, user_id)
    analysis["category_name"] = CATEGORY_NAMES[analysis["category"]]
    analysis["level_name"] = LEVEL_NAMES[analysis["level"]]
    return {
        "status": "success",
        "artifact_analysis": analysis,
        "extracted_chars": len(raw_text),
        "total_student_rating": summary["total_rating"],
        "ai_recommendations": summary["recommendations"],
        "validation": validation,
    }


# ------------------------------------------------------------------ оқытушы шешімі
REVIEW_ACTIONS = ("confirm", "reject", "revise")


def _log_review(conn, row, action: str, reviewer_id, comment: str) -> None:
    fresh = conn.execute("SELECT * FROM portfolios WHERE id=?", (row["id"],)).fetchone()
    conn.execute(
        "INSERT INTO portfolio_reviews(portfolio_id, reviewer_id, action, ai_score, teacher_score, final_score, comment) "
        "VALUES (?,?,?,?,?,?,?)",
        (row["id"], reviewer_id, action, fresh["ai_score"], fresh["teacher_score"], effective_score(fresh), comment))


def review_portfolio(conn, portfolio_id: int, action: str, score, comment: str, reviewer_id: int) -> None:
    """confirm - мақұлдау (балл өзгертілуі мүмкін), revise - түзетуге қайтару (пікір міндетті), reject - қабылдамау.
    Оқытушы бағасы (teacher_score) Gemini нәтижесінен бөлек сақталады; әр шешім portfolio_reviews тарихына жазылады."""
    if action not in REVIEW_ACTIONS:
        raise AppError(400, "Белгісіз әрекет.")
    row = conn.execute("SELECT * FROM portfolios WHERE id=?", (portfolio_id,)).fetchone()
    if row is None:
        raise AppError(404, "Жазба табылмады.")
    comment = (comment or "").strip()
    if action == "revise" and not comment:
        raise AppError(400, "Түзетуге қайтарғанда пікір жазу міндетті (студент не түзету керегін білуі тиіс).")
    if action == "confirm":
        if score is not None and (score < 0 or score > 1000):
            raise AppError(400, "Балл 0 мен 1000 аралығында болуы керек.")
        # балл өзгертілмесе - AI бағасы сақталады
        teacher_score = score if (score is not None and abs(score - row["ai_score"]) > 1e-9) else None
        # 5-этап (Б): мақұлдау сәтіндегі балл ресми балл ретінде бекітіледі; кейінгі салмақ өзгерісі оған әсер етпейді
        approved = teacher_score if teacher_score is not None else row["ai_score"]
        conn.execute(
            "UPDATE portfolios SET status='confirmed', teacher_score=?, approved_score=?, teacher_comment=? WHERE id=?",
            (teacher_score, approved, comment, portfolio_id),
        )
    elif action == "revise":
        conn.execute("UPDATE portfolios SET status='revision', teacher_score=NULL, approved_score=NULL, teacher_comment=? "
                     "WHERE id=?", (comment, portfolio_id))
    else:
        conn.execute(
            "UPDATE portfolios SET status='rejected', approved_score=NULL, teacher_comment=? WHERE id=?",
            (comment, portfolio_id),
        )
    _log_review(conn, row, {"confirm": "confirmed", "revise": "revision", "reject": "rejected"}[action],
                reviewer_id, comment)
    conn.commit()
    logger.info("Тексеру: portfolio_id=%s, әрекет=%s, тексеруші id=%s", portfolio_id, action, reviewer_id)


def review_history(conn, student_id: int) -> list:
    """Студенттің барлық жетістіктері бойынша бұрынғы шешімдер мен бағалар (жаңасы алдымен)."""
    rows = conn.execute(
        "SELECT r.id, r.portfolio_id, p.title, r.action, r.ai_score, r.teacher_score, r.final_score, r.comment, "
        "r.created_at, COALESCE(u.full_name,'') AS reviewer FROM portfolio_reviews r "
        "JOIN portfolios p ON p.id=r.portfolio_id LEFT JOIN users u ON u.id=r.reviewer_id "
        "WHERE p.user_id=? ORDER BY r.id DESC", (student_id,)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ файлды жүктеп алу / қайта жіберу
def artifact_file(conn, portfolio_id: int):
    """(абсолютті жол, түпнұсқа аты). Жол тек uploads/ ішінде болуы тиіс (path traversal қорғанысы)."""
    a = conn.execute("SELECT file_name, file_path FROM artifacts WHERE portfolio_id=?", (portfolio_id,)).fetchone()
    if a is None:
        raise AppError(404, "Файл табылмады.")
    base = get_settings().upload_dir.resolve()
    path = Path(a["file_path"]).resolve()
    if base not in path.parents or not path.is_file():
        logger.error("Файл жолы жарамсыз немесе жоқ: portfolio_id=%s", portfolio_id)
        raise AppError(404, "Файл табылмады.")
    return path, a["file_name"]


def resubmit_portfolio(conn, evaluator: PortfolioAIEvaluator, user_id: int, portfolio_id: int,
                       original_name: str, content: bytes, validator=None) -> dict:
    """Түзетуге қайтарылған жетістіктің файлын ауыстырады: қайта талдау, күйі 'pending'-ке оралады."""
    row = conn.execute("SELECT * FROM portfolios WHERE id=? AND user_id=?", (portfolio_id, user_id)).fetchone()
    if row is None:
        raise AppError(404, "Жетістік табылмады.")
    if row["status"] != "revision":
        raise AppError(409, "Файлды тек түзетуге қайтарылған жетістік үшін ауыстыруға болады.")
    if not content:
        raise AppError(400, "Жүктелген файл бос.")
    if len(content) > extractor.MAX_SIZE:
        raise AppError(413, "Файл көлемі 10 МБ-тан аспауы керек.")
    original_name = original_name or "file"
    ext = Path(original_name).suffix.lower()
    if ext not in extractor.ALLOWED_EXT or not extractor.signature_ok(ext, content):
        raise AppError(415, "Рұқсат етілмеген файл форматы. Тек PDF, DOCX, TXT, JPG, PNG қабылданады.")
    f_hash = evaluator.compute_file_hash(content)
    if conn.execute("SELECT 1 FROM artifacts WHERE hash=? AND portfolio_id<>?", (f_hash, portfolio_id)).fetchone():
        raise AppError(409, "Бұл құжат жүйеге бұрын жүктелген (дубликат).")
    raw_text = extractor.extract_text(ext, content)
    analysis = evaluator.classify_and_score(f"{row['title']} {row['description']} {raw_text}")

    old = conn.execute("SELECT file_path FROM artifacts WHERE portfolio_id=?", (portfolio_id,)).fetchone()
    upload_dir = get_settings().upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^\w.\-]", "_", original_name)
    path = upload_dir / f"{f_hash[:16]}_{safe_name}"
    path.write_bytes(content)
    try:
        conn.execute(
            "UPDATE portfolios SET category=?, level=?, completeness=?, ai_score=?, quality_factor=?, status='pending',"
            " teacher_score=NULL, approved_score=NULL WHERE id=?",
            (analysis["category"], analysis["level"], analysis["completeness"], analysis["ai_score"],
             analysis.get("quality_factor", 1.0), portfolio_id))
        conn.execute("UPDATE artifacts SET file_name=?, file_path=?, raw_text=?, hash=? WHERE portfolio_id=?",
                     (original_name, str(path), raw_text[:20000], f_hash, portfolio_id))
        conn.execute("INSERT INTO ai_evaluations(portfolio_id, score, confidence, feedback, engine) VALUES (?,?,?,?,?)",
                     (portfolio_id, analysis["ai_score"], analysis["confidence"],
                      analysis.get("feedback") or "", analysis.get("engine", "")))
        conn.execute("INSERT INTO portfolio_reviews(portfolio_id, reviewer_id, action, ai_score, final_score, comment) "
                     "VALUES (?,?,?,?,?,?)", (portfolio_id, user_id, "resubmitted", analysis["ai_score"],
                                              analysis["ai_score"], "Студент түзетілген файлды жіберді"))
        conn.commit()
    except Exception:
        conn.rollback()
        if old is None or str(path) != old["file_path"]:
            path.unlink(missing_ok=True)
        logger.exception("Қайта жіберу қатесі (portfolio_id=%s)", portfolio_id)
        raise
    if old and old["file_path"] != str(path):
        try:
            Path(old["file_path"]).resolve().relative_to(upload_dir.resolve())
            Path(old["file_path"]).unlink(missing_ok=True)
        except (ValueError, OSError):
            pass
    from . import validation_service
    validation = validation_service.try_validate_on_upload(conn, validator, portfolio_id, user_id)
    logger.info("Жетістік қайта жіберілді: user_id=%s, portfolio_id=%s", user_id, portfolio_id)
    analysis["category_name"] = CATEGORY_NAMES[analysis["category"]]
    analysis["level_name"] = LEVEL_NAMES[analysis["level"]]
    return {"status": "success", "artifact_analysis": analysis, "validation": validation}


# ------------------------------------------------------------------ есеп
def build_report(conn, student_id: int) -> dict:
    s = get_student(conn, student_id)
    from .auth_service import public_user
    data = summary_for(conn, student_id)
    data["student"] = public_user(dict(s))
    data["items"] = [i for i in data["items"] if i["status"] != "rejected"]
    return data
