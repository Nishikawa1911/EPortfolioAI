# test_api.py - толық HTTP сынағы (FastAPI TestClient). fastapi және httpx орнатылмаса, өткізілмейді.
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from tests.test_services import TXT  # noqa: E402

NEW_VALIDATOR_ROUTES = {
    ("GET", "/api/portfolio/{portfolio_id}/validation"),
    ("POST", "/api/portfolio/{portfolio_id}/validation/run"),
    ("POST", "/api/teacher/portfolio/{portfolio_id}/validation/review"),
    ("GET", "/api/validator/requirements"),
}

NEW_DASHBOARD_ROUTES = {
    ("GET", "/api/portfolio/{portfolio_id}/file"), ("POST", "/api/portfolio/{portfolio_id}/resubmit"),
    ("GET", "/api/admin/users"), ("POST", "/api/admin/users"), ("PUT", "/api/admin/users/{user_id}"),
    ("GET", "/api/admin/teachers/{teacher_id}/students"), ("PUT", "/api/admin/teachers/{teacher_id}/students"),
    ("GET", "/api/admin/stats"), ("GET", "/api/admin/logs"),
    ("GET", "/api/admin/ai-settings"), ("PUT", "/api/admin/ai-settings"),
}

NEW_STAGE5_ROUTES = {
    ("GET", "/api/teacher/overview"), ("GET", "/api/teacher/queue"),
    ("GET", "/api/admin/settings/history"), ("GET", "/api/admin/system-params"), ("PUT", "/api/admin/system-params"),
}

NEW_STAGE6_ROUTES = {   # 6-этап: практика құжаттарының файлдары (DOCX/PDF) және тапсырмалар
    ("POST", "/api/practice/docs/{doc_no}/file"), ("GET", "/api/practice/docs/{doc_no}/file"),
    ("GET", "/api/practice/docs/{doc_no}/pdf"), ("GET", "/api/practice/docs/{doc_no}/versions"),
    ("GET", "/api/practice/tasks"), ("POST", "/api/practice/tasks"),
    ("PUT", "/api/practice/tasks/{task_id}"), ("DELETE", "/api/practice/tasks/{task_id}"),
}

EXPECTED_API_ROUTES = {
    ("POST", "/api/auth/register"), ("POST", "/api/auth/login"), ("GET", "/api/me"),
    ("POST", "/api/portfolio/upload"),
    ("GET", "/api/teacher/students"), ("GET", "/api/teacher/student/{student_id}"),
    ("POST", "/api/teacher/portfolio/{portfolio_id}/review"),
    ("GET", "/api/admin/weights"), ("PUT", "/api/admin/weights"),
    ("GET", "/api/report/{student_id}"),
    ("GET", "/api/practice/me"), ("POST", "/api/practice/profile"), ("POST", "/api/practice/diary"),
    ("POST", "/api/practice/doc-status"), ("GET", "/api/teacher/practice/{student_id}"),
}


@pytest.fixture
def app(isolated_env):
    from app.main import create_app
    return create_app()


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def auth(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture
def H(client):
    return {
        "student": auth(client, "student@aogu.kz", "student123"),
        "teacher": auth(client, "teacher@aogu.kz", "teacher123"),
        "admin": auth(client, "admin@aogu.kz", "admin123"),
    }


def api_route_table(app) -> set:
    """(метод, жол) жиыны. 5-этап: FastAPI нұсқасына тәуелсіз - жаңа нұсқаларда (0.13x+) include_router
    маршруттарды орауыш ішінде (original_router) сақтайды, сондықтан рекурсивті жүреміз."""
    out = set()

    def walk(routes, prefix=""):
        for r in routes:
            sub = getattr(r, "original_router", None)
            if sub is not None:
                ctx = getattr(r, "include_context", None)
                walk(sub.routes, prefix + (getattr(ctx, "prefix", "") or ""))
                continue
            path, methods = getattr(r, "path", None), getattr(r, "methods", None)
            if path and methods and (prefix + path).startswith("/api"):
                out.update((m, prefix + path) for m in methods if m not in ("HEAD", "OPTIONS"))
    walk(app.routes)
    return out


def test_route_table_matches_version_1(app):
    got = api_route_table(app)
    assert got == (EXPECTED_API_ROUTES | NEW_VALIDATOR_ROUTES | NEW_DASHBOARD_ROUTES | NEW_STAGE5_ROUTES
                   | NEW_STAGE6_ROUTES)
    assert EXPECTED_API_ROUTES <= got  # 1-нұсқаның 15 маршруты өзгеріссіз


def test_index_and_static(client):
    r = client.get("/")
    assert r.status_code == 200 and "E-Portfolio" in r.text
    assert client.get("/static/index.html").status_code == 200


def test_docs_enabled_in_dev_disabled_in_production(client, isolated_env, monkeypatch):
    assert client.get("/docs").status_code == 200
    monkeypatch.setenv("EPORTFOLIO_ENV", "production")
    from app.main import create_app
    with TestClient(create_app()) as prod:
        assert prod.get("/docs").status_code == 404 and prod.get("/openapi.json").status_code == 404


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/me"), ("GET", "/api/teacher/students"), ("GET", "/api/admin/weights"),
    ("GET", "/api/report/1"), ("GET", "/api/practice/me"), ("POST", "/api/portfolio/upload"),
])
def test_protected_routes_need_token(client, method, path):
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers={"Authorization": "Bearer junk"}).status_code == 401


def test_role_matrix(client, H):
    assert client.get("/api/teacher/students", headers=H["student"]).status_code == 403
    assert client.get("/api/teacher/students", headers=H["teacher"]).status_code == 200
    assert client.get("/api/teacher/students", headers=H["admin"]).status_code == 200
    assert client.get("/api/admin/weights", headers=H["teacher"]).status_code == 403
    assert client.get("/api/admin/weights", headers=H["admin"]).status_code == 200
    assert client.put("/api/admin/weights", headers=H["teacher"],
                      json={"science": .3, "olympiad": .3, "project": .3, "social": .1}).status_code == 403
    assert client.post("/api/practice/profile", headers=H["teacher"], json={}).status_code == 403
    files = {"file": ("a.txt", TXT, "text/plain")}
    assert client.post("/api/portfolio/upload", headers=H["teacher"], data={"title": "x"}, files=files).status_code == 403
    assert client.get("/api/teacher/practice/3", headers=H["student"]).status_code == 403


def test_student_cannot_read_other_report(client, H):
    assert client.get("/api/report/3", headers=H["student"]).status_code == 200
    assert client.get("/api/report/1", headers=H["student"]).status_code == 403
    assert client.get("/api/report/3", headers=H["teacher"]).status_code == 200


def test_register_login_me(client):
    r = client.post("/api/auth/register", json={"full_name": "Жаңа Студент", "email": "n@x.kz", "password": "secret1"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "student"
    me = client.get("/api/me", headers={"Authorization": "Bearer " + r.json()["token"]}).json()
    assert me["user"]["email"] == "n@x.kz" and me["artifact_count"] == 0 and len(me["recommendations"]) == 4
    assert client.post("/api/auth/register", json={"full_name": "Жаңа Студент", "email": "n@x.kz", "password": "secret1"}).status_code == 409
    assert client.post("/api/auth/login", json={"email": "n@x.kz", "password": "bad"}).status_code == 401
    assert client.post("/api/auth/register", json={"email": "only"}).status_code == 422


def test_full_portfolio_flow(client, H):
    files = {"file": ("diploma.txt", TXT, "text/plain")}
    r = client.post("/api/portfolio/upload", headers=H["student"], data={"title": "Мақала"}, files=files)
    assert r.status_code == 200, r.text
    assert r.json()["artifact_analysis"]["engine"] == "tfidf-fallback"
    assert client.post("/api/portfolio/upload", headers=H["student"], data={"title": "Тағы"}, files=files).status_code == 409
    bad = {"file": ("x.exe", b"MZ", "application/octet-stream")}
    assert client.post("/api/portfolio/upload", headers=H["student"], data={"title": "x"}, files=bad).status_code == 415

    me = client.get("/api/me", headers=H["student"]).json()
    pid = me["items"][0]["id"]
    students = client.get("/api/teacher/students?group=етбқ", headers=H["teacher"]).json()["students"]
    assert students[0]["pending"] == 1
    r = client.post(f"/api/teacher/portfolio/{pid}/review", headers=H["teacher"],
                    json={"action": "confirm", "score": 33, "comment": "ок"})
    assert r.status_code == 200
    detail = client.get("/api/teacher/student/3", headers=H["teacher"]).json()
    assert detail["items"][0]["score"] == 33 and detail["student"]["email"] == "student@aogu.kz"
    assert client.get("/api/teacher/student/1", headers=H["teacher"]).status_code == 404
    assert client.post("/api/teacher/portfolio/999/review", headers=H["teacher"], json={"action": "reject"}).status_code == 404


def test_admin_weights_flow(client, H):
    new = {"science": 0.4, "olympiad": 0.3, "project": 0.2, "social": 0.1}
    assert client.put("/api/admin/weights", headers=H["admin"], json=new).json()["weights"] == new
    assert client.get("/api/admin/weights", headers=H["admin"]).json()["weights"] == new
    new["science"] = 2
    assert client.put("/api/admin/weights", headers=H["admin"], json=new).status_code == 400


def test_practice_flow(client, H):
    prof = {"org_name": "ЖШС Тест", "start_date": "2026-12-07", "end_date": "2026-12-08"}
    r = client.post("/api/practice/profile", headers=H["student"], json=prof)
    assert r.status_code == 200 and r.json()["practice"]["progress"]["total"] == 2
    assert client.post("/api/practice/diary", headers=H["student"],
                       json={"work_date": "2026-12-07", "entry_text": "Жұмыс"}).status_code == 200
    assert client.post("/api/practice/diary", headers=H["teacher"],
                       json={"work_date": "2026-12-07", "checked": True, "student_id": 3}).status_code == 200
    assert client.post("/api/practice/diary", headers=H["teacher"],
                       json={"work_date": "2026-12-07", "checked": True, "student_id": 999}).status_code == 404
    assert client.post("/api/practice/doc-status", headers=H["student"], json={"doc_no": 1, "status": "accepted"}).status_code == 403
    assert client.post("/api/practice/doc-status", headers=H["student"], json={"doc_no": 1, "status": "submitted"}).status_code == 200
    me = client.get("/api/practice/me", headers=H["student"]).json()
    assert me["progress"] == {"filled": 1, "total": 2} and me["diary"]["2026-12-07"]["checked"] is True
    t = client.get("/api/teacher/practice/3", headers=H["teacher"]).json()
    assert t["student"]["email"] == "student@aogu.kz" and t["doc_statuses"]["1"]["status"] == "submitted"


def test_unhandled_error_hides_details_and_is_logged(app, caplog):
    @app.get("/boom")
    def boom():
        raise RuntimeError("TOP-SECRET-INTERNALS")

    with TestClient(app, raise_server_exceptions=False) as c, caplog.at_level("ERROR"):
        r = c.get("/boom")
    assert r.status_code == 500 and "TOP-SECRET" not in r.text and "detail" in r.json()
    assert "TOP-SECRET-INTERNALS" in caplog.text
