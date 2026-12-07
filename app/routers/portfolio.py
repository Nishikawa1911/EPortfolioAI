# routers/portfolio.py - POST /api/portfolio/upload (студент)
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse

from ..database import connection
from ..deps import current_user, require_role
from ..services import access, extractor, portfolio_service
from ..state import get_evaluator, get_validator

router = APIRouter(tags=["portfolio"])


# async емес: Gemini/PDF өңдеу ағын пулында жұмыс істейді, сервердің оқиға циклін бұғаттамайды
@router.post("/api/portfolio/upload")
def upload_artifact(
    title: str = Form(...),
    description_text: str = Form(""),
    file: UploadFile = File(...),
    user: dict = Depends(require_role("student")),
):
    content = file.file.read(extractor.MAX_SIZE + 1)   # 8-этап: шектен артық оқымаймыз (жадты толтырудан қорғау)
    with connection() as conn:
        return portfolio_service.create_portfolio_item(
            conn, get_evaluator(), user["id"], title, description_text, file.filename or "file", content,
            validator=get_validator(),
        )


@router.get("/api/portfolio/{portfolio_id}/file")
def download_file(portfolio_id: int, user: dict = Depends(current_user)):
    """Жүктелген құжатты жүктеп алу: иесі студент, оның оқытушысы немесе әкімші."""
    with connection() as conn:
        access.require_portfolio_access(conn, user, portfolio_id)
        path, name = portfolio_service.artifact_file(conn, portfolio_id)
    return FileResponse(path, filename=name)


@router.post("/api/portfolio/{portfolio_id}/resubmit")
def resubmit(portfolio_id: int, file: UploadFile = File(...), user: dict = Depends(require_role("student"))):
    """Түзетуге қайтарылған жетістіктің файлын ауыстыру."""
    content = file.file.read(extractor.MAX_SIZE + 1)
    with connection() as conn:
        return portfolio_service.resubmit_portfolio(
            conn, get_evaluator(), user["id"], portfolio_id, file.filename or "file", content,
            validator=get_validator())
