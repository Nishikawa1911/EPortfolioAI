# routers/teacher.py - оқытушы кабинеті. Оқытушы тек өзіне тағайындалған студенттермен жұмыс істейді, әкімші - барлығымен.
from fastapi import APIRouter, Depends

from ..database import connection
from ..deps import require_role
from ..schemas import ReviewIn
from ..services import access, auth_service, portfolio_service, teacher_service

router = APIRouter(tags=["teacher"])


@router.get("/api/teacher/students")
def teacher_students(group: str = "", user: dict = Depends(require_role("teacher", "admin"))):
    with connection() as conn:
        totals = portfolio_service.all_student_totals(conn)
        allowed = access.assigned_student_ids(conn, user["id"]) if user["role"] == "teacher" else None
    return {"students": portfolio_service.filter_students_by_group(totals, group, allowed)}


@router.get("/api/teacher/student/{student_id}")
def teacher_student(student_id: int, user: dict = Depends(require_role("teacher", "admin"))):
    with connection() as conn:
        s = portfolio_service.get_student(conn, student_id)
        access.require_student_access(conn, user, student_id)
        data = portfolio_service.summary_for(conn, student_id)
        data["history"] = portfolio_service.review_history(conn, student_id)
    data["student"] = auth_service.public_user(dict(s))
    return data


@router.post("/api/teacher/portfolio/{portfolio_id}/review")
def review(portfolio_id: int, data: ReviewIn, user: dict = Depends(require_role("teacher", "admin"))):
    with connection() as conn:
        access.require_portfolio_access(conn, user, portfolio_id)
        portfolio_service.review_portfolio(conn, portfolio_id, data.action, data.score, data.comment, user["id"])
    return {"status": "ok"}


# ---------------- 5-этап: жалпы шолу және тексеру кезегі ----------------
@router.get("/api/teacher/overview")
def teacher_overview(user: dict = Depends(require_role("teacher", "admin"))):
    with connection() as conn:
        return teacher_service.overview(conn, user)


@router.get("/api/teacher/queue")
def teacher_queue(kind: str = "", limit: int = 200, user: dict = Depends(require_role("teacher", "admin"))):
    with connection() as conn:
        return {"queue": teacher_service.queue(conn, user, kind, limit)}
