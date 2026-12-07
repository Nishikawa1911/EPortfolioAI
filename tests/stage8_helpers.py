# stage8_helpers.py - 8-этап тесттеріне ортақ көмекшілер
import io
import json
from pathlib import Path

import pytest

from tests.http_harness import make_client
from tests.practice_fixtures import make_docx

case = pytest.mark.case
STUDENT = ("student@aogu.kz", "student123")
TEACHER = ("teacher@aogu.kz", "teacher123")
ADMIN = ("admin@aogu.kz", "admin123")

GOOD_PROJECT = (
    "Жоба атауы: EPortfolioAI - студенттердің электрондық портфолиосы. "
    "Мақсаты: студент жетістіктерін бір жерде жинау және бағалау мәселесін шешу. "
    "Қолданылған технологиялар: Python, FastAPI, SQLite, JavaScript, Gemini API. "
    "Негізгі функционалдығы: құжат жүктеу, AI талдау, оқытушы тексеруі, практика құжаттары. "
    "Нәтиже: жүйе жұмыс істейді, демо нұсқасы және GitHub сілтемесі бар. "
    "Автордың рөлі: барлық бөлімдерді өзім әзірледім, backend пен frontend жаздым. "
    "Қорытынды: болашақта мобильді қосымша жасау жоспарланып отыр. "
)


@pytest.fixture
def api(isolated_env):
    return make_client()


def login(api, who):
    r = api.post("/api/auth/login", json={"email": who[0], "password": who[1]})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def H(api, who):
    return login(api, who)


def make_pdf(text: str) -> bytes:
    """Мәтіні бар нақты PDF (reportlab + кириллица қарпі)."""
    reportlab = pytest.importorskip("reportlab")  # noqa: F841
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    font = next((p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                             "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                             "C:/Windows/Fonts/arial.ttf") if Path(p).exists()), None)
    if not font:
        pytest.skip("Кириллица қарпі табылмады")
    pdfmetrics.registerFont(TTFont("KZ", font))
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("KZ", 11)
    y = 800
    words, line = text.split(), ""
    for w in words:
        if len(line) + len(w) > 85:
            c.drawString(40, y, line); y -= 16; line = ""
        line += w + " "
    c.drawString(40, y, line)
    c.save()
    return buf.getvalue()


def upload(api, h, title, name, content, desc=""):
    return api.post("/api/portfolio/upload", headers=h, data={"title": title, "description_text": desc},
                    files={"file": (name, content)})


def docx_of(text: str) -> bytes:
    return make_docx([p for p in text.split(". ") if p])


def llm_json(**kw) -> str:
    base = {"compliance_score": 90, "found_sections": [], "missing_sections": [], "errors": [],
            "recommendations": [], "summary": "Қорытынды.", "topic_match": {"matches": True, "comment": ""}}
    base.update(kw)
    return json.dumps(base, ensure_ascii=False)
