# routers/practice.py - өндірістік практика API (өзгеріссіз URL-дар)
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse

from ..database import connection
from ..deps import current_user, require_role
from ..schemas import DiaryEntryIn, DocStatusIn, PracticeProfileIn, PracticeTaskIn, PracticeTaskUpdateIn, to_dict
from ..services import practice_docs, practice_service, practice_tasks

router = APIRouter(tags=["practice"])


@router.get("/api/practice/me")
def practice_me(user: dict = Depends(current_user)):
    with connection() as conn:
        return practice_service.practice_payload(conn, user["id"])


@router.post("/api/practice/profile")
def save_practice_profile(data: PracticeProfileIn, user: dict = Depends(require_role("student"))):
    with connection() as conn:
        return {"status": "ok", "practice": practice_service.save_profile(conn, user["id"], to_dict(data))}


@router.post("/api/practice/diary")
def save_practice_diary(data: DiaryEntryIn, user: dict = Depends(current_user)):
    with connection() as conn:
        practice_service.save_diary_entry(conn, user, data.work_date, data.entry_text, data.checked,
                                          data.teacher_comment, data.student_id)
    return {"status": "ok"}


@router.post("/api/practice/doc-status")
def save_practice_doc_status(data: DocStatusIn, user: dict = Depends(current_user)):
    with connection() as conn:
        practice_service.save_doc_status(conn, user, data.doc_no, data.status, data.teacher_comment, data.student_id)
    return {"status": "ok"}


@router.get("/api/teacher/practice/{student_id}")
def teacher_practice_student(student_id: int, user: dict = Depends(require_role("teacher", "admin"))):
    with connection() as conn:
        return practice_service.teacher_view(conn, student_id, user)


# ---------------- 6-этап: құжат файлдары (DOCX / PDF) және практика тапсырмалары ----------------
# Генераторлар браузерде қалды; мұнда тек дайын DOCX сақталады, тексеріледі және ашылады.
@router.post("/api/practice/docs/{doc_no}/file")
def upload_practice_doc(doc_no: int, file: UploadFile = File(...), submit: bool = Form(False),
                        user: dict = Depends(require_role("student"))):
    content = file.file.read(practice_docs.MAX_DOCX_BYTES + 1)
    with connection() as conn:
        return practice_docs.save_file(conn, user, doc_no, content, submit)


@router.get("/api/practice/docs/{doc_no}/versions")
def practice_doc_versions(doc_no: int, student_id: Optional[int] = None, user: dict = Depends(current_user)):
    with connection() as conn:
        return {"versions": practice_docs.versions(conn, user, doc_no, student_id)}


@router.get("/api/practice/docs/{doc_no}/file")
def download_practice_doc(doc_no: int, student_id: Optional[int] = None, version: Optional[int] = None,
                          user: dict = Depends(current_user)):
    with connection() as conn:
        path, name = practice_docs.get_docx(conn, user, doc_no, student_id, version)
    return FileResponse(path, filename=name, media_type=practice_docs.DOCX_MIME)


# async емес: LibreOffice түрлендіруі ағын пулында жүреді, оқиға циклі бұғатталмайды
@router.get("/api/practice/docs/{doc_no}/pdf")
def download_practice_pdf(doc_no: int, student_id: Optional[int] = None, version: Optional[int] = None,
                          user: dict = Depends(current_user)):
    with connection() as conn:
        path, name = practice_docs.get_pdf(conn, user, doc_no, student_id, version)
    return FileResponse(path, filename=name, media_type="application/pdf")


@router.get("/api/practice/tasks")
def list_practice_tasks(student_id: Optional[int] = None, user: dict = Depends(current_user)):
    with connection() as conn:
        return {"tasks": practice_tasks.list_tasks(conn, user, student_id)}


@router.post("/api/practice/tasks")
def create_practice_task(data: PracticeTaskIn, user: dict = Depends(current_user)):
    with connection() as conn:
        return practice_tasks.create_task(conn, user, data.title, data.description, data.due_date, data.student_id)


@router.put("/api/practice/tasks/{task_id}")
def update_practice_task(task_id: int, data: PracticeTaskUpdateIn, user: dict = Depends(current_user)):
    with connection() as conn:
        return practice_tasks.update_task(conn, user, task_id, to_dict(data))


@router.delete("/api/practice/tasks/{task_id}")
def delete_practice_task(task_id: int, user: dict = Depends(current_user)):
    with connection() as conn:
        practice_tasks.delete_task(conn, user, task_id)
    return {"status": "ok"}
