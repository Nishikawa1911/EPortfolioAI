# test_stage5_api.py - 5-этап HTTP тесттері (9-этапта test_stage5.py-ден бөлінді: бұрын модуль деңгейіндегі
# importorskip('httpx') сервис тесттерін де өткізіп жіберетін)
import json
import sys
import types
import pytest
from app import state
from app.errors import AppError
from app.services import access, admin_service as adm, auth_service, portfolio_service as ps, practice_service as pr
from app.services import teacher_service as ts, validation_service as vs
from app.services.ai_evaluator import PortfolioAIEvaluator
from app.services.document_validator import DocumentValidator
from tests.test_ai_evaluator import _fake_genai
from tests.test_dashboards import TXT, TXT2, pid_of, set_quality, upload
from tests.test_stage5 import NEW_W, portfolio, student2, teacher2  # noqa: F401  (fixture-лер)

# ======================================================================= HTTP: жаңа маршруттар және рұқсаттар
pytest.importorskip("httpx")
from tests.test_api import H, app, auth, client  # noqa: E402,F401  (pytest fixture-лері)


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/teacher/overview"), ("GET", "/api/teacher/queue"), ("GET", "/api/admin/settings/history"),
    ("GET", "/api/admin/system-params"), ("PUT", "/api/admin/system-params"),
])
def test_stage5_routes_need_token(client, method, path):
    assert client.request(method, path).status_code == 401


def test_stage5_role_matrix(client, H):
    for path in ("/api/teacher/overview", "/api/teacher/queue"):
        assert client.get(path, headers=H["student"]).status_code == 403
        assert client.get(path, headers=H["teacher"]).status_code == 200
        assert client.get(path, headers=H["admin"]).status_code == 200
    for path in ("/api/admin/settings/history", "/api/admin/system-params"):
        assert client.get(path, headers=H["teacher"]).status_code == 403
        assert client.get(path, headers=H["student"]).status_code == 403
        assert client.get(path, headers=H["admin"]).status_code == 200
    body = {"validator_max_runs": 3}
    assert client.put("/api/admin/system-params", headers=H["teacher"], json=body).status_code == 403
    assert client.put("/api/admin/users/3", headers=H["teacher"], json={"email": "x@y.kz"}).status_code == 403


def test_stage5_http_flow(client, H):
    files = {"file": ("a.txt", TXT, "text/plain")}
    assert client.post("/api/portfolio/upload", headers=H["student"], data={"title": "Мақала"}, files=files).status_code == 200
    q = client.get("/api/teacher/queue", headers=H["teacher"]).json()["queue"]
    assert len(q) == 1 and q[0]["needs_review"]
    ov = client.get("/api/teacher/overview", headers=H["teacher"]).json()
    assert ov["pending_items"] == 1 and ov["scope"] == "assigned"
    assert client.get("/api/teacher/queue?kind=zzz", headers=H["teacher"]).status_code == 400
    pid = q[0]["portfolio_id"]
    assert client.post(f"/api/teacher/portfolio/{pid}/review", headers=H["teacher"],
                       json={"action": "confirm", "comment": ""}).status_code == 200
    item = client.get("/api/teacher/student/3", headers=H["teacher"]).json()["items"][0]
    frozen = item["approved_score"]
    assert frozen == item["score"] == item["ai_score"]
    assert client.put("/api/admin/weights", headers=H["admin"], json=NEW_W).status_code == 200
    item = client.get("/api/teacher/student/3", headers=H["teacher"]).json()["items"][0]
    assert item["score"] == frozen and item["ai_score"] != frozen
    r = client.put("/api/admin/system-params", headers=H["admin"], json={"validator_max_runs": 4})
    assert r.status_code == 200 and r.json()["params"]["validator_max_runs"] == 4
    assert client.put("/api/admin/system-params", headers=H["admin"], json={"validator_max_runs": 0}).status_code == 400
    assert client.put("/api/admin/system-params", headers=H["admin"], json={"reset": True}).json()["params"]["source"][
        "validator_max_runs"] == "env"
    hist = client.get("/api/admin/settings/history", headers=H["admin"]).json()["history"]
    assert [x["key"] for x in hist] == ["system_params", "system_params", "weights"]
    stats = client.get("/api/admin/stats", headers=H["admin"]).json()
    assert stats["teacher_load"][0]["students"] == 1
    r = client.put("/api/admin/users/3", headers=H["admin"], json={"email": "renamed@aogu.kz"})
    assert r.status_code == 200 and r.json()["user"]["email"] == "renamed@aogu.kz"
    assert client.post("/api/auth/login", json={"email": "renamed@aogu.kz", "password": "student123"}).status_code == 200
    assert client.put("/api/admin/users/3", headers=H["admin"], json={"email": "teacher@aogu.kz"}).status_code == 409
