# test_stage8_functional.py - 8-этап: функционалдық тесттер (HTTP деңгейі, нақты маршруттар)
import io
import json
from pathlib import Path

import pytest

from app import state
from app.services.document_validator import DocumentValidator
from tests.practice_fixtures import FULL_PROFILE, DIARY
from tests.stage8_helpers import (ADMIN, GOOD_PROJECT, STUDENT, TEACHER, api, case, docx_of, llm_json,  # noqa: F401
                                  login, make_pdf, upload)

OLYMP = ("Республикалық олимпиада дипломы. Ұйымдастырушы: Білім министрлігі. Өткізілген күні мен орны: Астана, 2026. "
         "Деңгейі: республикалық. Қатысушы: Жақсылықова Рабиға. Нәтиже: І орын. Растау: диплом №15. ")


@case("Функционал: тіркелу", "Жаңа студентті тіркеу", "200, токен және student рөлі; қайта тіркелу 409")
def test_register(api, actual):
    r = api.post("/api/auth/register", json={"full_name": "Сәрсенбаева Әйгерім", "email": "AIGERIM@aogu.kz",
                                              "password": "qwerty12", "group_name": "ИНФ-21"})
    again = api.post("/api/auth/register", json={"full_name": "Сәрсенбаева Әйгерім", "email": "aigerim@aogu.kz", "password": "qwerty12"})
    short = api.post("/api/auth/register", json={"full_name": "Аты", "email": "s@aogu.kz", "password": "123"})
    me = api.get("/api/me", headers={"Authorization": "Bearer " + r.json()["token"]}).json()
    actual(f"тіркелу {r.status_code}, рөл {me['user']['role']}, пошта {me['user']['email']}; қайта: {again.status_code}; қысқа құпиясөз: {short.status_code}")
    assert r.status_code == 200 and me["user"]["role"] == "student" and me["user"]["email"] == "aigerim@aogu.kz"
    assert again.status_code == 409 and short.status_code == 400


@case("Функционал: кіру", "Дұрыс және қате деректермен кіру", "Дұрыс - 200 және токен; қате - 401; бұғатталған - 403")
def test_login(api, actual):
    ok = api.post("/api/auth/login", json={"email": " Student@AOGU.kz ", "password": "student123"})
    bad = api.post("/api/auth/login", json={"email": "student@aogu.kz", "password": "nope00"})
    ha = login(api, ADMIN)
    api.put("/api/admin/users/2", headers=ha, json={"is_active": False})
    blocked = api.post("/api/auth/login", json={"email": "teacher@aogu.kz", "password": "teacher123"})
    actual(f"дұрыс {ok.status_code}, қате {bad.status_code}, бұғатталған {blocked.status_code}")
    assert ok.status_code == 200 and ok.json()["token"].count(".") == 2 and bad.status_code == 401 and blocked.status_code == 403


@case("Функционал: рөлдер", "Әр рөл өз панелін алады", "/api/me рөлі; студентте портфолио деректері, оқытушы мен әкімшіде жоқ")
def test_roles(api, actual):
    out = {}
    for who in (STUDENT, TEACHER, ADMIN):
        me = api.get("/api/me", headers=login(api, who)).json()
        out[me["user"]["role"]] = "items" in me
    actual(str(out))
    assert out == {"student": True, "teacher": False, "admin": False}


@case("Функционал: құжат жүктеу", "TXT, DOCX, PDF жүктеу", "Үшеуі де 200; AI балл мен санат қайтарылады; мәтін оқылады")
def test_upload_formats(api, actual):
    h = login(api, STUDENT)
    rs = {"txt": upload(api, h, "Олимпиада дипломы", "d.txt", OLYMP.encode()),
          "docx": upload(api, h, "IT-жоба: EPortfolioAI", "жоба.docx", docx_of(GOOD_PROJECT)),
          "pdf": upload(api, h, "Олимпиада сертификаты", "cert.pdf", make_pdf(OLYMP + " Екінші кезең."))}
    info = {k: (r.status_code, r.json().get("extracted_chars")) for k, r in rs.items()}
    actual(", ".join(f"{k}: статус {s}, оқылған таңба {c}" for k, (s, c) in info.items()))
    assert all(s == 200 and c > 100 for s, c in info.values())
    assert all(r.json()["artifact_analysis"]["category"] in ("science", "olympiad", "project", "social") for r in rs.values())


@case("Функционал: құжатты оқу", "Мәтін алу (қазақ әріптерімен)", "TXT (UTF-8/CP1251), DOCX, PDF мәтіні дұрыс оқылады")
def test_extract_text(actual):
    from app.services import extractor
    s = "Әліпби: ә, і, ң, ғ, ү, ұ, қ, ө, һ. Жоба атауы"
    got = {"txt-utf8": extractor.extract_text(".txt", s.encode("utf-8")),
           "txt-cp1251": extractor.extract_text(".txt", "Привет мир, проект".encode("cp1251")),
           "docx": extractor.extract_text(".docx", docx_of(s)),
           "pdf": extractor.extract_text(".pdf", make_pdf(s))}
    actual(" | ".join(f"{k}: {v[:40]!r}" for k, v in got.items()))
    assert "ә, і, ң, ғ, ү, ұ, қ, ө, һ" in got["txt-utf8"] and "Привет мир" in got["txt-cp1251"]
    assert "ә, і, ң, ғ, ү, ұ, қ, ө, һ" in got["docx"] and "Жоба атауы" in " ".join(got["pdf"].split())


@case("Функционал: Gemini Validator", "Жүктеу кезінде құжат тексеріледі",
      "Нәтижеде compliance_score, status, found/missing, recommendations; ресми баллға әсер етпейді")
def test_validator_on_upload(api, actual):
    state.set_validator(DocumentValidator(llm_call=lambda s, p: llm_json(
        compliance_score=95, found_sections=[{"id": "project_name", "evidence": "Жоба атауы: EPortfolioAI"},
                                             {"id": "goal", "evidence": "студент жетістіктерін бір жерде жинау"}],
        missing_sections=[{"id": "role", "reason": "жоқ"}])))
    h = login(api, STUDENT)
    r = upload(api, h, "IT-жоба: EPortfolioAI", "жоба.docx", docx_of(GOOD_PROJECT))
    v = r.json()["validation"]
    item = api.get("/api/me", headers=h).json()["items"][0]
    actual(f"engine={v['engine']}, сәйкестік {v['compliance_score']}%, табылған {len(v['found_sections'])}, "
           f"жетіспейтін {len(v['missing_sections'])}; AI балл {item['ai_score']} = қорытынды балл {item['score']}")
    assert v["engine"].startswith("gemini") and v["found_sections"] and v["missing_sections"] and v["recommendations"]
    assert item["score"] == item["ai_score"] and r.json()["artifact_analysis"]["ai_score"] == item["ai_score"]


@case("Функционал: JSON нәтижесі", "Validator нәтижесінің JSON құрылымы",
      "Барлық міндетті өрістер және дұрыс типтер; студентке raw_response берілмейді, оқытушыға беріледі")
def test_validator_json_schema(api, actual):
    state.set_validator(DocumentValidator(llm_call=lambda s, p: llm_json(compliance_score=70)))
    h = login(api, STUDENT)
    upload(api, h, "Олимпиада дипломы", "d.txt", OLYMP.encode())
    v = api.get("/api/portfolio/1/validation", headers=h).json()
    vt = api.get("/api/portfolio/1/validation", headers=login(api, TEACHER)).json()["validation"]
    val = v["validation"]
    types = {"compliance_score": (int, float), "status": str, "found_sections": list, "missing_sections": list,
             "errors": list, "recommendations": list, "summary": str, "engine": str, "is_fallback": bool, "review": dict}
    bad = [k for k, t in types.items() if not isinstance(val.get(k), t)]
    actual(f"runs={v['runs']}, қате типтер: {bad or 'жоқ'}, студентте raw: {'raw_response' in val}, оқытушыда raw: {'raw_response' in vt}")
    assert not bad and val["status"] in ("ok", "needs_fix", "fail") and "raw_response" not in val and "raw_response" in vt


@case("Функционал: дерекқорға сақтау", "Жүктеу, тексеру, шешім дерекқорға жазылады",
      "portfolios, artifacts, ai_evaluations, document_validations, portfolio_reviews жолдары; файл дискіде")
def test_db_persistence(api, actual):
    h, ht = login(api, STUDENT), login(api, TEACHER)
    upload(api, h, "Олимпиада дипломы", "d.txt", OLYMP.encode())
    api.post("/api/teacher/portfolio/1/review", headers=ht, json={"action": "confirm", "score": 77, "comment": "Жақсы"})
    from app.database import connection
    with connection() as c:
        counts = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("portfolios", "artifacts", "ai_evaluations", "document_validations", "portfolio_reviews")}
        p = c.execute("SELECT status, teacher_score, approved_score FROM portfolios").fetchone()
        path = Path(c.execute("SELECT file_path FROM artifacts").fetchone()[0])
    actual(f"{counts}; мәртебе {p['status']}, оқытушы балы {p['teacher_score']}, бекітілген {p['approved_score']}; файл бар: {path.exists()}")
    assert all(v == 1 for v in counts.values()) and p["status"] == "confirmed" and p["teacher_score"] == 77 and path.exists()


@case("Функционал: студент панелі", "Студент панелінің деректері", "Рейтинг, саны, орны, жетістіктер, ұсыныстар; PDF есеп деректері")
def test_student_panel(api, actual):
    h = login(api, STUDENT)
    upload(api, h, "Олимпиада дипломы", "d.txt", OLYMP.encode())
    me = api.get("/api/me", headers=h).json()
    rep = api.get("/api/report/3", headers=h)
    actual(f"рейтинг {me['total_rating']}, саны {me['artifact_count']}, орны {me['rank']}/{me['students_total']}, ұсыныс {len(me['recommendations'])}; есеп {rep.status_code}")
    assert me["artifact_count"] == 1 and me["rank"] == 1 and me["total_rating"] > 0 and rep.status_code == 200


@case("Функционал: оқытушы панелі", "Оқытушы студентті тексереді",
      "Студенттер тізімі, портфолио, шолу/кезек, мақұлдау/түзетуге/қабылдамау, тарих")
def test_teacher_panel(api, actual):
    hs, ht = login(api, STUDENT), login(api, TEACHER)
    for t in ("Олимпиада дипломы", "Екінші олимпиада", "Үшінші олимпиада"):
        upload(api, hs, t, f"{t}.txt", (t + ". " + OLYMP).encode())
    lst = api.get("/api/teacher/students", headers=ht).json()["students"]
    ov = api.get("/api/teacher/overview", headers=ht).json()
    q = api.get("/api/teacher/queue", headers=ht).json()["queue"]
    codes = [api.post(f"/api/teacher/portfolio/{i}/review", headers=ht, json=b).status_code for i, b in
             ((1, {"action": "confirm"}), (2, {"action": "revise", "comment": "Растау құжатын қосыңыз"}), (3, {"action": "reject", "comment": "Сәйкес емес"}))]
    no_comment = api.post("/api/teacher/portfolio/1/review", headers=ht, json={"action": "revise"}).status_code
    d = api.get("/api/teacher/student/3", headers=ht).json()
    st = sorted(i["status"] for i in d["items"])
    actual(f"тізімде {len(lst)} студент, күтуде {ov['pending_items']}, кезекте {len(q)}; шешімдер {codes}; пікірсіз түзету {no_comment}; мәртебелер {st}; тарих {len(d['history'])}")
    assert len(lst) == 1 and ov["pending_items"] == 3 and len(q) == 3 and codes == [200, 200, 200]
    assert no_comment == 400 and st == ["confirmed", "rejected", "revision"] and len(d["history"]) == 3


@case("Функционал: әкімші панелі", "Әкімші функциялары",
      "Пайдаланушы қосу, рөл, бұғаттау, тағайындау, статистика, салмақтар, AI/Validator параметрлері, журнал, тарих")
def test_admin_panel(api, actual):
    ha = login(api, ADMIN)
    new = api.post("/api/admin/users", headers=ha, json={"full_name": "Жаңа Оқытушы", "email": "t2@aogu.kz", "password": "123456", "role": "teacher"})
    tid = new.json()["user"]["id"]
    res = {
        "қосу": new.status_code,
        "тағайындау": api.put(f"/api/admin/teachers/{tid}/students", headers=ha, json={"student_ids": [3]}).status_code,
        "рөл": api.put(f"/api/admin/users/{tid}", headers=ha, json={"role": "admin"}).status_code,
        "бұғаттау": api.put(f"/api/admin/users/{tid}", headers=ha, json={"is_active": False}).status_code,
        "өзін бұғаттау": api.put("/api/admin/users/1", headers=ha, json={"is_active": False}).status_code,
        "статистика": api.get("/api/admin/stats", headers=ha).status_code,
        "салмақтар": api.put("/api/admin/weights", headers=ha, json={"science": 0.9, "olympiad": 0.8, "project": 1.0, "social": 0.6}).status_code,
        "AI параметрлері": api.get("/api/admin/ai-settings", headers=ha).status_code,
        "Validator параметрлері": api.put("/api/admin/system-params", headers=ha, json={"validator_max_runs": 3}).status_code,
        "журнал": api.get("/api/admin/logs", headers=ha).status_code,
        "тарих": api.get("/api/admin/settings/history", headers=ha).status_code,
    }
    hist = api.get("/api/admin/settings/history", headers=ha).json()["history"]
    actual(", ".join(f"{k}: {v}" for k, v in res.items()) + f"; тарих жазбалары: {len(hist)}")
    assert res.pop("өзін бұғаттау") == 400 and all(v == 200 for v in res.values()) and len(hist) >= 2


@case("Функционал: 12 практика құжаты", "Студент құжатты жібереді, оқытушы ашады және қабылдайды",
      "DOCX сақталады, оқытушы DOCX/PDF жүктейді, мәртебе «қабылданды», кейін ауыстыруға болмайды")
def test_practice_flow(api, actual):
    from tests.practice_fixtures import correct_docx
    hs, ht = login(api, STUDENT), login(api, TEACHER)
    assert api.post("/api/practice/profile", headers=hs, json=FULL_PROFILE).status_code == 200
    for d, t in DIARY.items():
        api.post("/api/practice/diary", headers=hs, json={"work_date": d, "entry_text": t})
    from app.database import connection
    with connection() as c:
        docs = {n: correct_docx(c, 3, n) for n in range(1, 13)}
    codes = [api.post(f"/api/practice/docs/{n}/file", headers=hs, data={"submit": "true"},
                      files={"file": (f"{n}.docx", docs[n])}).status_code for n in range(1, 13)]
    me = api.get("/api/practice/me", headers=hs).json()
    submitted = sum(1 for v in me["doc_statuses"].values() if v["status"] == "submitted")
    dl = api.get("/api/practice/docs/7/file?student_id=3", headers=ht)
    pdf = api.get("/api/practice/docs/7/pdf?student_id=3", headers=ht)
    acc = api.post("/api/practice/doc-status", headers=ht, json={"doc_no": 7, "status": "accepted", "student_id": 3}).status_code
    locked = api.post("/api/practice/docs/7/file", headers=hs, data={"submit": "true"}, files={"file": ("7.docx", docs[7])}).status_code
    actual(f"жіберу: {sorted(set(codes))}, жіберілген {submitted}/12; DOCX {dl.status_code}, PDF {pdf.status_code}; қабылдау {acc}; кейін ауыстыру {locked}")
    assert codes == [200] * 12 and submitted == 12 and dl.status_code == 200 and dl.content == docs[7]
    assert pdf.status_code in (200, 503) and acc == 200 and locked == 409
    if pdf.status_code == 200:
        assert pdf.content.startswith(b"%PDF")


@case("Функционал: PDF/DOCX экспорт", "Экспорттың барлық түрлері",
      "Практика DOCX және PDF (LibreOffice), жетістік файлын жүктеу, есеп деректері (JSON)")
def test_exports(api, actual):
    from app.services import practice_docs
    from tests.practice_fixtures import correct_docx
    hs, ht = login(api, STUDENT), login(api, TEACHER)
    api.post("/api/practice/profile", headers=hs, json=FULL_PROFILE)
    from app.database import connection
    with connection() as c:
        d1 = correct_docx(c, 3, 1)
    api.post("/api/practice/docs/1/file", headers=hs, data={"submit": "false"}, files={"file": ("1.docx", d1)})
    upload(api, hs, "Олимпиада дипломы", "диплом.txt", OLYMP.encode())
    docx = api.get("/api/practice/docs/1/file", headers=hs)
    pdf = api.get("/api/practice/docs/1/pdf", headers=hs)
    f = api.get("/api/portfolio/1/file", headers=ht)
    rep = api.get("/api/report/3", headers=ht).json()
    has_lo = practice_docs.find_soffice() is not None
    actual(f"DOCX {docx.status_code} ({docx.content[:2]!r}), PDF {pdf.status_code} (LibreOffice: {has_lo}), жетістік файлы {f.status_code}, есеп кілттері {sorted(rep)[:4]}")
    assert docx.status_code == 200 and docx.content[:2] == b"PK" and f.status_code == 200 and f.content == OLYMP.encode()
    assert (pdf.status_code == 200 and pdf.content.startswith(b"%PDF")) if has_lo else pdf.status_code == 503
