# test_stage6_ui.py - 6-этап: интерфейстің практика бөлімі нақты браузерде (студент -> оқытушы сценарийі).
# HTTP қабаты (FastAPI) орнына /api сұраныстары тікелей сервис функцияларына жіберіледі - бұл интерфейс пен
# бизнес-логиканың бірге жұмысын тексереді. FastAPI маршруттарының өзі test_stage6_api.py-де тексеріледі.
import email.parser
import email.policy
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from app.errors import AppError
from app.services import practice_docs as pd
from app.services import practice_service as pr
from app.services import practice_tasks as pt
from tests.practice_fixtures import FULL_PROFILE, STUDENT_NAME, fill_student
from tests.test_practice_docs_12 import _launch

sync_api = pytest.importorskip("playwright.sync_api")
INDEX = Path(__file__).resolve().parent.parent / "static" / "index.html"
BASE = "http://eportfolio.test"


def _multipart(content_type: str, body: bytes) -> dict:
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(
        b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body)
    return {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
            for part in msg.iter_parts()}


class FakeApi:
    """/api/... -> сервис функциялары (нақты SQLite дерекқоры)."""

    def __init__(self, conn):
        self.conn, self.user = conn, None

    def __call__(self, route):
        req = route.request
        url = urlparse(req.url)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        sid = int(q["student_id"]) if "student_id" in q else None
        ver = int(q["version"]) if "version" in q else None
        path, m, c, u = url.path, req.method, self.conn, self.user
        try:
            if path == "/api/practice/me":
                return self.json(route, pr.practice_payload(c, u["id"]))
            if (mt := re.fullmatch(r"/api/teacher/practice/(\d+)", path)):
                return self.json(route, pr.teacher_view(c, int(mt.group(1)), u))
            if path == "/api/practice/doc-status" and m == "POST":
                d = req.post_data_json
                pr.save_doc_status(c, u, d["doc_no"], d["status"], d.get("teacher_comment", ""), d.get("student_id"))
                return self.json(route, {"status": "ok"})
            if (mt := re.fullmatch(r"/api/practice/docs/(\d+)/(file|pdf)", path)):
                n = int(mt.group(1))
                if m == "POST":
                    form = _multipart(req.headers["content-type"], req.post_data_buffer)
                    return self.json(route, pd.save_file(c, u, n, form["file"], form["submit"] == b"true"))
                getter = pd.get_docx if mt.group(2) == "file" else pd.get_pdf
                p, name = getter(c, u, n, sid, ver)
                return route.fulfill(status=200, body=p.read_bytes(),
                                     headers={"content-type": "application/octet-stream"})
            if path == "/api/practice/tasks" and m == "POST":
                d = req.post_data_json
                return self.json(route, pt.create_task(c, u, d["title"], d.get("description", ""),
                                                       d.get("due_date", ""), d.get("student_id")))
            if (mt := re.fullmatch(r"/api/practice/tasks/(\d+)", path)):
                if m == "PUT":
                    return self.json(route, pt.update_task(c, u, int(mt.group(1)), req.post_data_json))
                pt.delete_task(c, u, int(mt.group(1)))
                return self.json(route, {"status": "ok"})
            return self.json(route, {"detail": "not in fake"}, 404)
        except AppError as e:
            return self.json(route, {"detail": e.detail}, e.status_code)

    @staticmethod
    def json(route, data, status=200):
        route.fulfill(status=status, body=json.dumps(data, ensure_ascii=False),
                      headers={"content-type": "application/json; charset=utf-8"})


@pytest.fixture
def ui(db, student, teacher):
    fill_student(db, student)
    api = FakeApi(db)
    with sync_api.sync_playwright() as p:
        b = _launch(p)
        page = b.new_page(accept_downloads=True)
        errors, dialogs = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        page.route(f"{BASE}/api/**", api)
        page.route(f"{BASE}/", lambda r: r.fulfill(status=200, body=INDEX.read_bytes(),
                                                     headers={"content-type": "text/html; charset=utf-8"}))
        page.goto(BASE + "/")

        def login(user):
            api.user = user
            page.evaluate("u => { token = 'test'; me = {user: u}; }",
                          {"id": user["id"], "full_name": user["full_name"], "role": user["role"]})

        yield page, api, login, errors, dialogs
        b.close()


def test_student_submit_pdf_tasks_then_teacher_opens_and_accepts(ui, db, student, teacher):
    page, api, login, errors, dialogs = ui
    login(student)
    page.evaluate("prSwitchAppMode('practice')")
    page.wait_for_function("document.querySelectorAll('#prDocsGrid .card').length === 12")
    assert page.inner_text("#prReadyDocs") == "12 / 12"

    # студент 7-құжатты тексеруге жібереді (браузер жасайды -> сервер тексереді, сақтайды)
    page.locator("#prDocsGrid .card").nth(6).get_by_text("Тексеруге жіберу").click()
    page.wait_for_function("document.querySelector('#prDocsGrid .card:nth-child(7)').innerText.includes('1-нұсқа')")
    assert "тексеруге жіберілді" in page.inner_text("#toasts")      # 7-этап: alert орнына хабарлама (toast)
    assert pr.practice_payload(db, student["id"])["doc_statuses"]["7"]["status"] == "submitted"

    # PDF жүктеу
    if pd.find_soffice():
        with page.expect_download() as dl:
            page.locator("#prDocsGrid .card").nth(3).get_by_text("PDF").click()
        assert dl.value.suggested_filename == "04_Күнделік-есеп.pdf"
        assert Path(dl.value.path()).read_bytes().startswith(b"%PDF")

    # тапсырма қосу
    page.evaluate("prSwitchTab('tasks')")
    page.fill("#pt_title", "Есептің 2-бөлімін жазу")
    page.click("text=+ Қосу")
    page.wait_for_function("document.querySelector('#prTasksList').innerText.includes('Есептің 2-бөлімін жазу')")
    assert [t["title"] for t in pt.list_tasks(db, student)] == ["Есептің 2-бөлімін жазу"]

    # оқытушы студенттің құжатын ашады және қабылдайды
    login(teacher)
    page.evaluate("show('teacher'); document.getElementById('practiceSection').classList.add('hidden');"
                  "document.getElementById('studentDetail').classList.remove('hidden')")
    page.evaluate(f"loadPracticeFor({student['id']})")
    page.wait_for_function("document.querySelector('#detailPractice').innerText.includes('1-нұсқа')")
    page.evaluate(f"tpPreview({student['id']}, 7)")
    page.wait_for_function("document.querySelector('#valBody').innerText.includes('кәсіби білімді шыңдау')")
    body = page.inner_text("#valBody")
    assert "КІРІСПЕ" in body and "ә" in body
    page.evaluate("closeValidation()")
    page.evaluate(f"practiceDoc({student['id']}, 7, 'accepted')")
    page.wait_for_function("document.querySelector('#detailPractice').innerText.includes('Қабылданды')")
    assert pr.practice_payload(db, student["id"])["doc_statuses"]["7"]["status"] == "accepted"

    # оқытушы тапсырма береді
    page.fill("#tt_title", "Желі схемасы")
    page.evaluate(f"tpTaskAdd({student['id']})")
    page.wait_for_function("document.querySelector('#detailPractice').innerText.includes('Желі схемасы')")

    # студент: қабылданған құжат бекітілген - жіберу батырмасы өшірулі, Word серверден жүктеледі
    login(student)
    page.evaluate("closeValidation(); show('student'); prSwitchAppMode('practice'); prSwitchTab('docs')")
    page.wait_for_function("document.querySelector('#prDocsGrid .card:nth-child(7)').innerText.includes('🔒')")
    assert page.locator("#prDocsGrid .card").nth(6).get_by_text("Тексеруге жіберу").is_disabled()
    with page.expect_download() as dl:
        page.locator("#prDocsGrid .card").nth(6).get_by_text("Word").click()
    stored, _ = pd.get_docx(db, student, 7)
    assert Path(dl.value.path()).read_bytes() == stored.read_bytes()
    assert errors == []


def test_submit_disabled_when_fields_empty(ui, db, student):
    page, api, login, errors, dialogs = ui
    pr.save_profile(db, student["id"], dict(FULL_PROFILE, dean=""))
    login(student)
    page.evaluate("prSwitchAppMode('practice')")
    page.wait_for_function("document.querySelectorAll('#prDocsGrid .card').length === 12")
    card = page.locator("#prDocsGrid .card").nth(1)
    assert "Факультет деканы" in card.inner_text()
    assert card.get_by_text("Тексеруге жіберу").is_disabled()
    # браузерді айналып өтіп жіберсе де, сервер қабылдамайды
    r = page.evaluate("prUploadGenerated(2, true).then(() => 'ok', e => e.message)")
    assert "Факультет деканы" in r
    assert STUDENT_NAME and errors == []
