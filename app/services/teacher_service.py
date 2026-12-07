# teacher_service.py - 5-этап: оқытушы кабинетінің жалпы шолуы және тексеру кезегі (FastAPI-ға тәуелсіз).
# Оқытушы тек өзіне тағайындалған студенттерді, әкімші барлық студентті көреді (access.py ережелерімен бірдей).
from __future__ import annotations

from typing import List, Tuple

from ..constants import CATEGORY_NAMES
from ..errors import AppError
from .practice_docs import DOCS

QUEUE_KINDS = ("", "portfolio", "validation", "practice", "task")   # task - 6-этап
PRACTICE_DOC_LIMIT = 12


def _scope(user: dict) -> Tuple[str, tuple]:
    """Студенттер аясы: SQL ішкі сұранысы және оның параметрлері."""
    if user["role"] == "admin":
        return "SELECT id FROM users WHERE role='student'", ()
    if user["role"] == "teacher":
        return "SELECT student_id FROM teacher_students WHERE teacher_id=?", (user["id"],)
    raise AppError(403, "Бұл әрекетке рұқсатыңыз жоқ.")


_LATEST_VAL = ("LEFT JOIN document_validations v ON v.id = "
               "(SELECT MAX(id) FROM document_validations WHERE portfolio_id=p.id) ")


def overview(conn, user: dict) -> dict:
    scope, args = _scope(user)
    one = lambda sql: conn.execute(sql, args).fetchone()[0]
    return {
        "scope": "all" if user["role"] == "admin" else "assigned",
        "students": one(f"SELECT COUNT(*) FROM users WHERE role='student' AND id IN ({scope})"),
        "items_total": one(f"SELECT COUNT(*) FROM portfolios WHERE user_id IN ({scope})"),
        "pending_items": one(f"SELECT COUNT(*) FROM portfolios WHERE status='pending' AND user_id IN ({scope})"),
        "revision_items": one(f"SELECT COUNT(*) FROM portfolios WHERE status='revision' AND user_id IN ({scope})"),
        "confirmed_items": one(f"SELECT COUNT(*) FROM portfolios WHERE status='confirmed' AND user_id IN ({scope})"),
        "validation_pending": one(
            f"SELECT COUNT(*) FROM portfolios p {_LATEST_VAL}"
            f"WHERE v.id IS NOT NULL AND v.review_status='pending' AND p.status<>'rejected' AND p.user_id IN ({scope})"),
        "practice_submitted": one(
            f"SELECT COUNT(*) FROM practice_doc_status WHERE status='submitted' AND user_id IN ({scope})"),
        "diary_unchecked": one(
            f"SELECT COUNT(*) FROM practice_diary WHERE checked=0 AND TRIM(entry_text)<>'' AND user_id IN ({scope})"),
        # 6-этап: студент "орындалды" деп белгілеген, оқытушы шешімін күтетін тапсырмалар
        "practice_tasks_done": one(
            f"SELECT COUNT(*) FROM practice_tasks WHERE status='done' AND user_id IN ({scope})"),
    }


def queue(conn, user: dict, kind: str = "", limit: int = 200) -> List[dict]:
    """Оқытушының шешімін күтетін жұмыстар, ескісі алдымен (FIFO).
    portfolio - тексеру күтетін жетістік; validation - Validator нәтижесі оқытушы шолуын күтеді;
    practice - студент жіберген практика құжаты; task - студент орындалды деп белгілеген практика тапсырмасы."""
    if kind not in QUEUE_KINDS:
        raise AppError(400, "Белгісіз кезек түрі.")
    limit = max(1, min(int(limit), 500))
    scope, args = _scope(user)
    out: List[dict] = []
    if kind in ("", "portfolio", "validation"):
        rows = conn.execute(
            "SELECT p.id, p.user_id, p.title, p.category, p.status, p.ai_score, p.created_at, "
            "u.full_name, u.group_name, v.compliance_score, v.review_status, v.is_fallback, v.created_at AS v_created "
            f"FROM portfolios p JOIN users u ON u.id=p.user_id {_LATEST_VAL}"
            f"WHERE p.user_id IN ({scope}) AND (p.status='pending' OR "
            "(v.id IS NOT NULL AND v.review_status='pending' AND p.status<>'rejected')) ORDER BY p.created_at, p.id",
            args).fetchall()
        for r in rows:
            needs_review = r["status"] == "pending"
            needs_val = r["review_status"] == "pending"
            if kind == "portfolio" and not needs_review:
                continue
            if kind == "validation" and not needs_val:
                continue
            out.append({
                "type": "portfolio", "portfolio_id": r["id"], "student_id": r["user_id"],
                "student_name": r["full_name"], "group_name": r["group_name"], "title": r["title"],
                "category_name": CATEGORY_NAMES.get(r["category"], r["category"]), "status": r["status"],
                "ai_score": r["ai_score"], "created_at": r["created_at"],
                "needs_review": needs_review, "needs_validation_review": needs_val,
                # Gemini нәтижесі тек ақпарат үшін, ресми баға емес
                "compliance_score": r["compliance_score"], "validation_fallback": bool(r["is_fallback"] or 0),
            })
    if kind in ("", "practice"):
        rows = conn.execute(
            "SELECT d.user_id, d.doc_no, d.updated_at, u.full_name, u.group_name FROM practice_doc_status d "
            f"JOIN users u ON u.id=d.user_id WHERE d.status='submitted' AND d.user_id IN ({scope}) "
            "ORDER BY d.updated_at, d.id", args).fetchall()
        out.extend({"type": "practice", "student_id": r["user_id"], "student_name": r["full_name"],
                    "group_name": r["group_name"], "doc_no": r["doc_no"], "created_at": r["updated_at"],
                    "title": f"Практика құжаты №{r['doc_no']}",
                    "doc_title": DOCS.get(r["doc_no"], ("",))[0]} for r in rows)
    if kind in ("", "task"):
        rows = conn.execute(
            "SELECT t.id, t.user_id, t.title, t.updated_at, u.full_name, u.group_name FROM practice_tasks t "
            f"JOIN users u ON u.id=t.user_id WHERE t.status='done' AND t.user_id IN ({scope}) "
            "ORDER BY t.updated_at, t.id", args).fetchall()
        out.extend({"type": "task", "task_id": r["id"], "student_id": r["user_id"], "student_name": r["full_name"],
                    "group_name": r["group_name"], "created_at": r["updated_at"],
                    "title": f"Практика тапсырмасы: {r['title']}"} for r in rows)
    out.sort(key=lambda x: (x["created_at"] or ""))
    return out[:limit]

