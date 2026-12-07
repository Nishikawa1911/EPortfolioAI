# routers/report.py - GET /api/report/{student_id}
from fastapi import APIRouter, Depends, HTTPException

from ..database import connection
from ..deps import current_user
from ..services import access, portfolio_service

router = APIRouter(tags=["report"])


@router.get("/api/report/{student_id}")
def report(student_id: int, user: dict = Depends(current_user)):
    if user["role"] == "student" and user["id"] != student_id:
        raise HTTPException(status_code=403, detail="Бұл есепке рұқсатыңыз жоқ.")
    with connection() as conn:
        if user["role"] == "teacher":
            portfolio_service.get_student(conn, student_id)      # жоқ студент -> 404
            access.require_student_access(conn, user, student_id)
        return portfolio_service.build_report(conn, student_id)
