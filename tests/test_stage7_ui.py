# test_stage7_ui.py - 7-этап: дизайн және қолдану ыңғайлылығы (нақты браузерде).
# /api жауаптары тест ішінде беріледі - мұнда тек интерфейс тексеріледі (сервер логикасы өзгермеді).
import json
from pathlib import Path

import pytest

from tests.test_practice_docs_12 import _launch

sync_api = pytest.importorskip("playwright.sync_api")
INDEX = Path(__file__).resolve().parent.parent / "static" / "index.html"
BASE = "http://eportfolio.test"

VALIDATION = {
    "status": "needs_fix", "compliance_score": 64, "is_fallback": False, "summary": "Құжатта негізгі бөлімдердің көбі бар.",
    "topic_match": {"matches": True, "comment": "Тақырып сәйкес."},
    "found_sections": [{"title": "Кіріспе", "evidence": "Жұмыстың мақсаты..."}, {"title": "Қорытынды", "evidence": "Қорыта келе..."}],
    "missing_sections": [{"title": "Әдебиеттер тізімі", "required": True, "reason": "Табылмады"},
                         {"title": "Қосымша", "required": False, "reason": "Жоқ"}],
    "errors": ["Беттер нөмірленбеген"], "recommendations": ["Әдебиеттер тізімін қосыңыз"],
    "engine": "gemini", "requirements_key": "project", "requirements_version": 1, "created_at": "2026-12-05 10:00",
    "review": {"status": "pending", "label": "", "score": None, "comment": ""},
}
ITEM = {"id": 7, "title": "Курстық жұмыс: E-Portfolio жүйесі", "file_name": "курстық.docx", "teacher_comment": "",
        "status": "pending", "category_name": "IT-жоба / стартап", "level_name": "Республикалық", "completeness": 1,
        "ai_score": 70, "score": 70, "approved_score": None, "validation": VALIDATION}
ME = {"user": {"id": 3, "full_name": "Жақсылықова Рабиға", "role": "student", "email": "student@aogu.kz", "group_name": "ЕТБҚ-31"},
      "total_rating": 165, "artifact_count": 1, "rank": 1, "students_total": 1, "items": [ITEM],
      "recommendations": ["Ғылыми конференцияға қатысыңыз."]}
STATS = {"users": {"total": 3, "blocked": 0, "by_role": {"student": 1, "teacher": 1, "admin": 1}},
         "portfolios": {"total": 3, "avg_ai_score": 53.3, "by_status": {"pending": 3}, "by_category": {"project": 2, "olympiad": 1},
                        "by_level": {"international": 3}, "by_engine": {"gemini": 3}},
         "validator": {"total_runs": 3, "avg_compliance": 60, "fallback_runs": 0, "teacher_review": {"pending": 3}},
         "assignments": {"unassigned_students": 0}, "practice": {"doc_statuses": {}, "profiles": 1}, "teacher_load": []}


@pytest.fixture(params=[1280, 820, 390], ids=["desktop", "tablet", "phone"])
def page(request):
    calls = []

    def api(route):
        calls.append((route.request.method, route.request.url))
        path = route.request.url.replace(BASE, "")
        if path == "/api/me":
            body, status = ME, 200
        elif path == "/api/admin/stats":
            body, status = STATS, 200
        elif path == "/api/auth/login":
            body, status = {"detail": "Пошта немесе құпиясөз қате."}, 401
        else:
            body, status = {"detail": "жоқ"}, 404
        route.fulfill(status=status, body=json.dumps(body, ensure_ascii=False), content_type="application/json")

    with sync_api.sync_playwright() as p:
        b = _launch(p)
        pg = b.new_page(viewport={"width": request.param, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route(f"{BASE}/api/**", api)
        pg.route(f"{BASE}/", lambda r: r.fulfill(status=200, body=INDEX.read_bytes(),
                                                   headers={"content-type": "text/html; charset=utf-8"}))
        pg.goto(BASE + "/")
        pg.calls, pg.errors, pg.width = calls, errors, request.param
        yield pg
        assert errors == []
        b.close()


def no_horizontal_overflow(pg):
    return pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def login_as_student(pg):
    pg.evaluate("token = 't'; localStorage.setItem('ep_token', 't'); boot()")
    pg.wait_for_function("document.querySelector('#myItems table') !== null")


def test_auth_page_validation_and_tabs(page):
    assert page.is_visible("#auth") and no_horizontal_overflow(page)
    page.click("#authBtn")                                  # бос форма серверге жіберілмейді
    assert "толтырыңыз" in page.inner_text("#authMsg")
    assert page.eval_on_selector("#email", "e => e.classList.contains('invalid')")
    assert not [c for c in page.calls if "/api/auth/" in c[1]]
    page.fill("#email", "қате-пошта")
    page.fill("#password", "123456")
    page.click("#authBtn")
    assert "форматы қате" in page.inner_text("#authMsg")
    page.click("#pwToggle")
    assert page.get_attribute("#password", "type") == "text"
    page.click("#tabReg")
    assert page.inner_text("#authTitle") == "Студент ретінде тіркелу" and page.is_visible("#fullName")
    assert page.is_visible("#pwHint") and page.inner_text("#authBtn") == "Тіркелу"
    page.click("#tabLogin")
    page.fill("#email", "student@aogu.kz")
    page.press("#password", "Enter")                        # Enter арқылы жіберу
    page.wait_for_function("document.querySelector('#authMsg').innerText.includes('қате')")
    assert "Пошта немесе құпиясөз қате." in page.inner_text("#authMsg")


def test_student_dashboard_layout(page):
    login_as_student(page)
    assert page.inner_text("#whoAvatar") == "ЖР" and page.inner_text("#stHello") == "Сәлеметсіз бе, Рабиға!"
    assert "Қош келдіңіз" not in page.inner_text("#toasts")   # boot() өзі хабарлама шығармайды
    assert page.get_attribute("#modePortfolioBtn", "aria-current") == "page"
    # кесте ұяшықтарында баған атауы бар (смартфонда карточка болып көрсетіледі)
    labels = page.eval_on_selector_all("#myItems td", "tds => tds.map(t => t.dataset.label)")
    assert "Атауы" in labels and "Мәртебе" in labels
    assert no_horizontal_overflow(page)
    if page.width <= 680:
        assert page.eval_on_selector("#myItems tr.rt-head", "e => getComputedStyle(e).display") == "none"


def test_gemini_result_is_visual_and_modal_closes(page):
    login_as_student(page)
    assert "64%" in page.inner_text("#myItems") and page.query_selector("#myItems .meter i")
    page.evaluate("openValidation(7)")
    body = page.inner_text("#valBody")
    assert "ресми баға емес" in body and "64%" in body and "табылған бөлімдер: 2 / 4" in body
    assert page.query_selector("#valBody .gauge") and len(page.query_selector_all("#valBody .val-box")) == 4
    assert "Әдебиеттер тізімі" in body and "Әдебиеттер тізімін қосыңыз" in body
    assert no_horizontal_overflow(page)
    page.keyboard.press("Escape")
    assert page.is_hidden("#valModal")
    if page.width > 680:                                    # смартфонда терезе бүкіл экранды алады, фон жоқ
        page.evaluate("openValidation(7)")
        page.mouse.click(3, 890)                            # фонды басу - жабу
        assert page.is_hidden("#valModal")


def test_upload_dropzone_rejects_bad_file(page):
    login_as_student(page)
    page.set_input_files("#upFile", files=[{"name": "virus.exe", "mimeType": "application/octet-stream", "buffer": b"MZ"}])
    assert "қолданылмайды" in page.inner_text("#toasts")
    assert page.evaluate("$('upFile').files.length") == 0
    page.set_input_files("#upFile", files=[{"name": "диплом.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 test"}])
    assert "диплом.pdf" in page.inner_text("#dropText")
    assert page.eval_on_selector("#drop", "e => e.classList.contains('has-file')")
    page.click("#upBtn")                                    # атауы жоқ - жіберілмейді
    assert "атауын енгізіңіз" in page.inner_text("#upMsg")
    assert not [c for c in page.calls if "/upload" in c[1]]
    page.click("#dropText button")                          # файлды алып тастау
    assert page.evaluate("$('upFile').files.length") == 0


def test_toasts(page):
    page.evaluate("toast('Сақталды', 'good'); toast('Қате шықты', 'err'); for (let i=0;i<5;i++) toast('x'+i)")
    assert len(page.query_selector_all("#toasts .toast")) == 4      # көп болса, ескілері кетеді
    page.evaluate("toast('Жаңа', 'err')")
    t = page.query_selector_all("#toasts .toast")[-1]
    assert t.get_attribute("role") == "alert" and "Қате" in t.inner_text()
    t.query_selector("button").click()
    assert "Жаңа" not in page.inner_text("#toasts")


def test_admin_stats_bars(page):
    page.evaluate("me = {user: {id: 1, full_name: 'Әкімші', role: 'admin'}}; token = 't'; loadStats()")
    page.wait_for_function("document.querySelectorAll('#statsBox .bar').length > 0")
    text = page.inner_text("#statsBox")
    assert "IT-жоба / стартап" in text and "Халықаралық" in text and "Студент" in text
    assert len(page.query_selector_all("#statsBox .val-box")) == 6
