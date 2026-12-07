# test_stage6_api.py - 6-этап: жаңа HTTP маршруттары (FastAPI TestClient). fastapi/httpx жоқ болса, өткізіледі.
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("multipart")

from fastapi.testclient import TestClient  # noqa: E402

from tests.practice_fixtures import FULL_PROFILE, correct_docx, make_docx  # noqa: E402

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture
def client(isolated_env):
    from app.main import create_app
    with TestClient(create_app(), raise_server_exceptions=False) as c:
        yield c


def login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture
def H(client):
    return {"student": login(client, "student@aogu.kz", "student123"),
            "teacher": login(client, "teacher@aogu.kz", "teacher123"),
            "admin": login(client, "admin@aogu.kz", "admin123")}


def upload(client, h, n, content, submit):
    return client.post(f"/api/practice/docs/{n}/file", headers=h, data={"submit": "true" if submit else "false"},
                       files={"file": (f"{n}.docx", content, DOCX)})


def test_practice_docs_http_flow(client, H):
    assert client.post("/api/practice/profile", headers=H["student"], json=FULL_PROFILE).status_code == 200
    from app.database import connection
    with connection() as conn:
        good = correct_docx(conn, 3, 7)
    r = upload(client, H["student"], 7, good, True)
    assert r.status_code == 200 and r.json()["status"] == "submitted" and r.json()["version"] == 1
    assert upload(client, H["teacher"], 7, good, True).status_code == 403          # тек студент жүктейді
    assert upload(client, H["student"], 7, b"not docx", False).status_code == 400
    assert upload(client, H["student"], 6, make_docx(["Жоспар"]), True).status_code == 422  # тақырыптар жоқ

    me = client.get("/api/practice/me", headers=H["student"]).json()
    assert me["doc_files"]["7"]["submitted"]["version"] == 1 and me["missing_fields"]["7"] == []

    r = client.get("/api/practice/docs/7/file?student_id=3", headers=H["teacher"])
    assert r.status_code == 200 and r.content == good
    assert "filename*=utf-8''" in r.headers["content-disposition"]                 # қазақша файл атауы
    assert client.get("/api/practice/docs/7/file", headers=H["teacher"]).status_code == 400
    assert client.get("/api/practice/docs/7/file?student_id=999", headers=H["teacher"]).status_code == 404
    assert client.get("/api/practice/docs/7/file", headers={}).status_code == 401
    assert client.get("/api/practice/docs/7/versions", headers=H["student"]).json()["versions"][0]["version"] == 1

    pdf = client.get("/api/practice/docs/7/pdf?student_id=3", headers=H["teacher"])
    assert pdf.status_code in (200, 503)
    if pdf.status_code == 200:
        assert pdf.content.startswith(b"%PDF")

    assert client.post("/api/practice/doc-status", headers=H["teacher"],
                       json={"doc_no": 7, "status": "accepted", "student_id": 3}).status_code == 200
    assert upload(client, H["student"], 7, good, False).status_code == 409             # бекітілген


def test_practice_tasks_http_flow(client, H):
    r = client.post("/api/practice/tasks", headers=H["teacher"], json={"title": "Схема", "student_id": 3})
    assert r.status_code == 200
    tid = r.json()["id"]
    assert client.get("/api/practice/tasks", headers=H["student"]).json()["tasks"][0]["id"] == tid
    assert client.put(f"/api/practice/tasks/{tid}", headers=H["student"], json={"status": "accepted"}).status_code == 403
    assert client.put(f"/api/practice/tasks/{tid}", headers=H["student"],
                      json={"status": "done", "student_report": "Дайын"}).status_code == 200
    q = client.get("/api/teacher/queue?kind=task", headers=H["teacher"]).json()["queue"]
    assert [x["task_id"] for x in q] == [tid]
    assert client.delete(f"/api/practice/tasks/{tid}", headers=H["student"]).status_code == 403
    assert client.delete(f"/api/practice/tasks/{tid}", headers=H["teacher"]).status_code == 200
    assert client.post("/api/practice/tasks", headers=H["student"], json={"title": ""}).status_code == 400
