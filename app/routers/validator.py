# routers/validator.py - Document Validator: нәтижені көру, қайта тексеру, оқытушы шолуы, талаптар тізімі
from fastapi import APIRouter, Depends

from ..database import connection
from ..deps import current_user, require_role
from ..schemas import ValidationReviewIn
from ..services import access, validation_service
from ..services.document_validator import DISCLAIMER, load_requirements
from ..state import get_validator

router = APIRouter(tags=["validator"])


@router.get("/api/portfolio/{portfolio_id}/validation")
def get_validation(portfolio_id: int, user: dict = Depends(current_user)):
    with connection() as conn:
        return validation_service.get_validation(conn, portfolio_id, user)


# async емес: Gemini шақыруы ағын пулында жұмыс істейді
@router.post("/api/portfolio/{portfolio_id}/validation/run")
def run_validation(portfolio_id: int, user: dict = Depends(current_user)):
    with connection() as conn:
        return {"validation": validation_service.student_rerun(conn, get_validator(), portfolio_id, user)}


@router.post("/api/teacher/portfolio/{portfolio_id}/validation/review")
def review_validation(portfolio_id: int, data: ValidationReviewIn,
                      user: dict = Depends(require_role("teacher", "admin"))):
    with connection() as conn:
        access.require_portfolio_access(conn, user, portfolio_id)
        return {"validation": validation_service.review_validation(
            conn, portfolio_id, user["id"], data.status, data.comment, data.score)}


@router.get("/api/validator/requirements")
def requirements(user: dict = Depends(current_user)):
    reqs = load_requirements()
    return {
        "version": reqs.version, "disclaimer": DISCLAIMER,
        "categories": {k: {"title": s.title, "sections": [
            {"id": x.id, "title": x.title, "description": x.description, "required": x.required} for x in s.sections]}
            for k, s in reqs.sets.items()},
    }
