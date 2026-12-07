# test_practice_docs_12.py - 6-этап: 12 құжаттың ӘРҚАЙСЫСЫНА жеке тест.
# Құжаттар нақты интерфейстегі генераторлармен (static/index.html, GEN[1..12]) нақты браузерде жасалады,
# содан кейін сервер тексерісі, сақтау және PDF экспорты тексеріледі.
# Қажет: playwright (+ Chromium немесе Google Chrome). Болмаса, тесттер өткізіледі (skip).
#   pip install playwright && python -m playwright install chromium
import base64
import io
import json
import os
import shutil
import zipfile
from pathlib import Path

import pytest

from app.services import practice_docs as pd
from tests.practice_fixtures import DIARY, FULL_PROFILE, KAZAKH_LETTERS, STUDENT_NAME, WORK_DAYS, fill_student

sync_api = pytest.importorskip("playwright.sync_api")
INDEX = Path(__file__).resolve().parent.parent / "static" / "index.html"

# Шаблонның өз құрылымы сақталғанын көрсететін тұрақты мәтіндер (шаблонда бұрыннан бар)
STRUCTURE = {
    1: ["Қ.Жұбанов атындағы Ақтөбе өңірлік университеті", "Өндірістік практикаға арналған", "Студент-практикант"],
    2: ["СТУДЕНТТЕРГЕ АРНАЛҒАН НҰСҚАУ", "«Бекітемін»", "«Келісілді»", "деканы"],
    3: ["Қ.Жұбанов атындағы Ақтөбе өңірлік университеті", "КҮНДЕЛІК"],
    4: ["Өндірістік практикадан өтуі туралы күнделік-есеп", "Білім алушы", "Басталуы", "Аяқталуы"],
    5: ["Қ.Жұбанов атындағы Ақтөбе өңірлік университеті", "ЕСЕБІ"],
    6: ["Жоспар", "Кіріспе", "1. Ұйыммен танысу", "Қорытынды", "Пайдаланылған әдебиеттер тізімі"],
    7: ["КІРІСПЕ"],
    8: ["Ұйыммен танысу", "1.1", "1.2", "1.3", "1.4"],
    9: ["2. Жүйені талдау", "2.1. Деректер қоры"],
    10: ["МІНЕЗДЕМЕ", "Кәсіпорын орнынан практика жетекшісі"],
    11: ["Пікір", "Кәсіпорынның, мекеменің атауы", "мөрдің"],
    12: ["Сауалнама", "Ұйымның атауы"],
}


def _launch(p):
    exe = os.environ.get("EPORTFOLIO_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
    try:
        return p.chromium.launch(args=["--no-sandbox"])
    except Exception:
        if not exe:
            pytest.skip("Chromium / Chrome табылмады")
        return p.chromium.launch(executable_path=exe, args=["--no-sandbox"])


def _page_data(profile, diary, days):
    return {"profile": profile, "main_sections": json.loads(profile.get("main_sections") or "[]"),
            "working_days": days, "diary": {d: {"text": t, "checked": False, "comment": ""} for d, t in diary.items()},
            "doc_statuses": {}, "progress": {}}


GEN_JS = """async (d)=>{ me={user:{id:3, full_name:d.name}}; prData=d.data; prMainDraft=d.data.main_sections;
  const c=prBuildDocCtx(); const out={docs:{}, miss:missingFields(c), html:{}};
  for(let n=1;n<=12;n++){ const u=await GEN[n](c); let s=''; for(let i=0;i<u.length;i++) s+=String.fromCharCode(u[i]);
    out.docs[n]=btoa(s); out.html[n]=await docxToHtml(u); }
  return out; }"""


@pytest.fixture(scope="module")
def browser_page():
    with sync_api.sync_playwright() as p:
        b = _launch(p)
        page = b.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/api/**", lambda r: r.fulfill(status=401, body='{"detail":"offline"}',
                                                     content_type="application/json"))
        page.goto(INDEX.as_uri())
        page.wait_for_function("typeof GEN !== 'undefined' && typeof JSZip !== 'undefined'")
        yield page, errors
        b.close()


def generate(page, profile, diary, days):
    res = page.evaluate(GEN_JS, {"name": STUDENT_NAME, "data": _page_data(profile, diary, days)})
    return ({int(n): base64.b64decode(s) for n, s in res["docs"].items()},
            {int(n): v for n, v in res["miss"].items()}, {int(n): v for n, v in res["html"].items()})


@pytest.fixture(scope="module")
def full_docs(browser_page):
    page, errors = browser_page
    docs, miss, html = generate(page, FULL_PROFILE, DIARY, WORK_DAYS)
    assert errors == []
    return docs, miss, html


@pytest.fixture
def filled(db, student):
    fill_student(db, student)
    return student


# ======================================================================= 12 жеке тест
@pytest.mark.parametrize("n", range(1, 13), ids=[f"doc{n:02d}" for n in range(1, 13)])
def test_document(n, full_docs, db, filled, teacher):
    docs, js_missing, html = full_docs
    content = docs[n]

    # 1) жарамды DOCX: zip, негізгі бөліктері бар, XML бүлінбеген
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        assert z.testzip() is None
        assert {"[Content_Types].xml", "word/document.xml", "word/styles.xml"} <= set(z.namelist())
    text = pd.docx_text(content)

    # 2) бос өріс жоқ (браузер есебі де, сервер есебі де)
    ctx = pd.build_ctx(db, filled["id"])
    assert js_missing[n] == [] and pd.missing_fields(ctx)[n] == []

    # 3) студент деректері автоматты толтырылған және сақталған профильмен сәйкес
    check = pd.check_document(n, ctx, text)
    assert check == {"missing": [], "mismatched": [], "wrong_template": False}

    # 4) шаблон құрылымы сақталған
    for phrase in STRUCTURE[n]:
        assert phrase in text, f"{n}-құжатта шаблон мәтіні жоқ: {phrase}"

    # 5) қазақ әріптері бүлінбеген (UTF-8, ауыстыру белгісі жоқ)
    assert "�" not in text and "Ә" not in text.encode("utf-8", "replace").decode("ascii", "ignore")
    used = {ch for v in pd.expected_values(n, ctx) for ch in v if ch in KAZAKH_LETTERS}
    assert all(ch in text for ch in used)
    if n != 9:   # 9-құжат тек студент мәтінінен тұрады
        assert any(ch in text for ch in KAZAKH_LETTERS)

    # 6) python-docx (Word-қа ұқсас оқырман) ашады
    docx = pytest.importorskip("docx")
    d = docx.Document(io.BytesIO(content))
    assert len(d.paragraphs) > 0

    # 7) алдын ала қарау (оқытушы да осы функциямен ашады) мәтінді көрсетеді
    assert (STRUCTURE[n][0] in html[n]) or (STRUCTURE[n][0].replace("«", "&laquo;") in html[n])

    # 8) серверге тексеруге жіберу -> сақталады, оқытушы аша алады
    meta = pd.save_file(db, filled, n, content, submit=True)
    assert meta["status"] == "submitted" and meta["mismatched"] == []
    path, name = pd.get_docx(db, teacher, n, filled["id"])
    assert path.read_bytes() == content and name.startswith(pd.DOCS[n][1])

    # 9) PDF экспорты (LibreOffice бар болса)
    if pd.find_soffice() is None:
        pytest.skip("LibreOffice жоқ: PDF тексерілмеді")
    pdf, pdf_name = pd.get_pdf(db, filled, n)
    assert pdf.read_bytes().startswith(b"%PDF") and pdf_name.endswith(".pdf")
    pypdf = pytest.importorskip("pypdf")
    pdf_text = "".join(p.extract_text() or "" for p in pypdf.PdfReader(str(pdf)).pages)
    probe = (pd.expected_values(n, ctx) or STRUCTURE[n])[0]
    assert " ".join(probe.split()[:2]) in " ".join(pdf_text.split()), f"PDF-те жоқ: {probe}"


# ======================================================================= браузер мен сервер ережелерінің бірдейлігі
PARTIALS = [
    {},
    {"faculty": "Физика-математика", "org_name": "ЖШС Тест", "start_date": "2026-01-12", "end_date": "2026-01-14"},
    dict(FULL_PROFILE, dean="", org_head="", intro_text=""),
    dict(FULL_PROFILE, org_supervisor="", main_sections="[]", sec_staff=""),
]


@pytest.mark.parametrize("idx", range(len(PARTIALS)))
def test_missing_fields_same_in_browser_and_server(idx, browser_page, db, student):
    page, _ = browser_page
    prof = dict({"city": "Ақтөбе", "main_sections": "[]"}, **PARTIALS[idx])
    days = [d for d in WORK_DAYS if prof.get("start_date") and prof["start_date"] <= d <= prof["end_date"]]
    diary = {d: DIARY[d] for d in days[:1]}
    fill_student(db, student, profile=prof, diary=diary)
    server_days = pd.build_ctx(db, student["id"])["days"]
    assert server_days == days
    _, js_missing, _ = generate(page, prof, diary, days)
    assert js_missing == pd.missing_fields(pd.build_ctx(db, student["id"]))


def test_empty_profile_flags_every_document_except_survey(browser_page):
    page, _ = browser_page
    _, miss, _ = generate(page, {"city": "Ақтөбе", "main_sections": "[]"}, {}, [])
    assert all(miss[n] for n in range(1, 12)) and miss[12] == []


def test_survey_is_unchanged_template(full_docs):
    docs, _, _ = full_docs
    html = INDEX.read_text(encoding="utf-8")
    line = next(x for x in html.split("\n") if x.startswith("const TEMPLATES="))
    templates = json.loads(line[len("const TEMPLATES="):line.index("};") + 1])
    assert docs[12] == base64.b64decode(templates["12"])


def test_dean_appears_in_instruction_doc(full_docs):
    docs, _, _ = full_docs
    assert "Адманова Г.Б" in pd.docx_text(docs[2])


def test_zip_with_all_12_documents(browser_page):
    page, _ = browser_page
    names = page.evaluate("""async (d)=>{ me={user:{id:3, full_name:d.name}}; prData=d.data; prMainDraft=d.data.main_sections;
        const blob=await zipAll(prBuildDocCtx()); const z=await JSZip.loadAsync(await blob.arrayBuffer());
        return Object.keys(z.files).sort(); }""", {"name": STUDENT_NAME, "data": _page_data(FULL_PROFILE, DIARY, WORK_DAYS)})
    assert names == sorted(pd.DOCS[n][1] + ".docx" for n in range(1, 13))
