# test_stage9_final.py - 9-этап: қорытынды тест. Қорғаудағы демонстрация сценарийі басынан аяғына дейін
# HTTP маршруттары арқылы (tests/http_harness.py: нақты FastAPI болса TestClient, жоқ болса нақты роутерлер + stub).
# Gemini желіге шықпайды: google.genai модулі жалған клиентпен алмастырылады (нақты кілт қажет емес),
# бірақ сервердің Gemini жолы (JSON талдау, дәлелді тексеру, балл есептеу) толық орындалады.
import json
import types

import pytest

from tests.practice_fixtures import DIARY, FULL_PROFILE, correct_docx
from tests.stage8_helpers import ADMIN, GOOD_PROJECT, STUDENT, TEACHER, api, docx_of, login, upload  # noqa: F401
from tests.test_ai_evaluator import _fake_genai
from tests.test_stage8_ai import EVID

case = pytest.mark.case


def gemini_router(prompt_log):
    """Жалған Gemini: Validator сұранысына талаптарға сай JSON, AI бағалаушыға бағалау JSON-ын қайтарады."""
    def generate_content(model=None, contents="", config=None):
        prompt_log.append(contents)
        if "ТАЛАПТАР ТІЗІМІ" in contents:            # Document Validator
            body = {"compliance_score": 92,
                    "found_sections": [{"id": k, "evidence": v} for k, v in EVID.items()],
                    "missing_sections": [], "errors": [],
                    "recommendations": ["Жоба сілтемесін қосыңыз."],
                    "summary": "Құжат жоба талаптарына сай.",
                    "topic_match": {"matches": True, "comment": ""}}
        else:                                         # AI бағалаушы
            body = {"category": "project", "level": "college", "completeness": 0.9, "confidence": 0.9,
                    "quality_factor": 1.1, "feedback": "Жоба толық сипатталған."}
        return types.SimpleNamespace(text=json.dumps(body, ensure_ascii=False))
    return generate_content


@case("Қорытынды: демонстрация сценарийі", "Студент → Gemini → оқытушы → есеп (барлық рөл, HTTP арқылы)",
      "Тіркелу, тағайындау, жүктеу, Gemini бағасы мен Validator нәтижесі, оқытушы шешімі, ресми балл, есеп")
def test_demo_scenario_portfolio(api, actual, monkeypatch):
    prompts = []
    _fake_genai(monkeypatch, gemini_router(prompts))

    # 1. Жаңа студент тіркеледі
    r = api.post("/api/auth/register", json={"full_name": "Сейітқали Аружан", "email": "aruzhan@college.kz",
                                             "password": "Aruzhan2026", "group_name": "ИС-31"})
    assert r.status_code == 200, r.text
    hs = login(api, ("aruzhan@college.kz", "Aruzhan2026"))
    sid = api.get("/api/me", headers=hs).json()["user"]["id"]
    ht, ha = login(api, TEACHER), login(api, ADMIN)

    # 2. Тағайындалмаған студент оқытушыға көрінбейді; әкімші тағайындайды
    before = [s["id"] for s in api.get("/api/teacher/students", headers=ht).json()["students"]]
    tid = next(u["id"] for u in api.get("/api/admin/users", headers=ha).json()["users"] if u["role"] == "teacher")
    cur = [s["id"] for s in api.get(f"/api/admin/teachers/{tid}/students", headers=ha).json()["students"]]
    assign = api.put(f"/api/admin/teachers/{tid}/students", headers=ha, json={"student_ids": cur + [sid]}).status_code
    after = [s["id"] for s in api.get("/api/teacher/students", headers=ht).json()["students"]]

    # 3. Студент жобаны жүктейді: AI бағасы (Gemini) және Document Validator (Gemini)
    up = upload(api, hs, "IT-жоба: EPortfolioAI", "жоба.docx", docx_of(GOOD_PROJECT))
    body = up.json()
    pid = api.get("/api/me", headers=hs).json()["items"][0]["id"]
    an, val = body["artifact_analysis"], body["validation"]

    # 4. Студенттің өзгенің жетістігін көруі / оқытушы шешімі тыйылған
    foreign = api.get(f"/api/portfolio/{pid}/file", headers=login(api, STUDENT)).status_code
    student_review = api.post(f"/api/teacher/portfolio/{pid}/review", headers=hs, json={"action": "confirm"}).status_code

    # 5. Оқытушы: кезек, Validator нәтижесімен келісу, мақұлдау
    queue = api.get("/api/teacher/queue", headers=ht).json()["queue"]
    vrev = api.post(f"/api/teacher/portfolio/{pid}/validation/review", headers=ht,
                    json={"status": "agreed", "comment": "Келісемін"}).status_code
    rev = api.post(f"/api/teacher/portfolio/{pid}/review", headers=ht,
                   json={"action": "confirm", "score": 88, "comment": "Жақсы жоба"}).status_code

    # 6. Әкімші салмақты өзгертсе де мақұлданған балл өзгермейді; есеп
    w = api.get("/api/admin/weights", headers=ha).json()["weights"]
    w2 = dict(w, project=round(min(1.0, w["project"] + 0.1), 2))
    wput = api.put("/api/admin/weights", headers=ha, json=w2).status_code
    rep = api.get(f"/api/report/{sid}", headers=hs)
    stats = api.get("/api/admin/stats", headers=ha).json()

    actual(f"тіркелу 200; тағайындауға дейін көрінді={sid in before}, кейін={sid in after}; "
           f"AI: {an['engine']}, {an['category']}, {an['ai_score']}; Validator: {val['engine']}, "
           f"{val['compliance_score']}%, fallback={val['is_fallback']}; бөтен файл {foreign}, "
           f"студент шешімі {student_review}; келісу {vrev}, мақұлдау {rev}; салмақ {wput}; есеп {rep.status_code}")

    assert sid not in before and assign == 200 and sid in after
    assert up.status_code == 200 and an["engine"].startswith("gemini:") and an["category"] == "project"
    assert val["engine"].startswith("gemini") and not val["is_fallback"] and val["compliance_score"] >= 80
    assert len(val["found_sections"]) == 7 and val["missing_sections"] == []
    assert any("ТАЛАПТАР ТІЗІМІ" in p for p in prompts) and any("ТАЛАПТАР ТІЗІМІ" not in p for p in prompts)
    assert foreign in (403, 404) and student_review == 403
    assert any(q.get("portfolio_id", q.get("id")) == pid for q in queue)
    assert vrev == 200 and rev == 200 and wput == 200 and rep.status_code == 200
    item = next(i for i in api.get(f"/api/teacher/student/{sid}", headers=ht).json()["items"] if i["id"] == pid)
    assert item["status"] == "confirmed" and item["approved_score"] == 88
    assert stats  # статистика қайтарылады


@case("Қорытынды: 12 практика құжаты", "Профиль, күнделік, 12 құжатты жіберу, оқытушы 12-сін қабылдайды",
      "12/12 жіберіледі, 12/12 қабылданады, бекітілген құжатты ауыстыру 409, оқытушы 12 файлды жүктей алады")
def test_demo_scenario_practice_12(api, actual):
    hs, ht = login(api, STUDENT), login(api, TEACHER)
    assert api.post("/api/practice/profile", headers=hs, json=FULL_PROFILE).status_code == 200
    for d, t in DIARY.items():
        assert api.post("/api/practice/diary", headers=hs, json={"work_date": d, "entry_text": t}).status_code == 200
    from app.database import connection
    with connection() as c:
        docs = {n: correct_docx(c, 3, n) for n in range(1, 13)}
    sent = [api.post(f"/api/practice/docs/{n}/file", headers=hs, data={"submit": "true"},
                     files={"file": (f"{n}.docx", docs[n])}).status_code for n in range(1, 13)]
    got = [api.get(f"/api/practice/docs/{n}/file?student_id=3", headers=ht).content == docs[n] for n in range(1, 13)]
    acc = [api.post("/api/practice/doc-status", headers=ht,
                    json={"doc_no": n, "status": "accepted", "student_id": 3}).status_code for n in range(1, 13)]
    st = api.get("/api/teacher/practice/3", headers=ht).json()
    statuses = st.get("doc_statuses") or {}
    accepted = sum(1 for v in statuses.values() if v.get("status") == "accepted")
    locked = api.post("/api/practice/docs/5/file", headers=hs, data={"submit": "true"},
                      files={"file": ("5.docx", docs[5])}).status_code
    actual(f"жіберу {sent.count(200)}/12, оқытушы жүктеді {sum(got)}/12, қабылдау {acc.count(200)}/12, "
           f"қабылданған мәртебе {accepted}/12, бекітілгенді ауыстыру {locked}")
    assert sent == [200] * 12 and all(got) and acc == [200] * 12 and accepted == 12 and locked == 409


@case("Қорытынды: Gemini жоқ кезде", "GEMINI_API_KEY жоқ: жүйе тоқтамайды",
      "AI бағалау TF-IDF резервіне, Validator ережеге негізделген тексеруге өтеді, нәтиже «жеңілдетілген» деп белгіленеді")
def test_without_gemini_key(api, actual, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    up = upload(api, login(api, STUDENT), "IT-жоба: EPortfolioAI", "жоба.docx", docx_of(GOOD_PROJECT)).json()
    an, val = up["artifact_analysis"], up["validation"]
    actual(f"AI: {an['engine']}; Validator: {val['engine']}, fallback={val['is_fallback']}, {val['compliance_score']}%")
    assert an["engine"] == "tfidf-fallback" and val["is_fallback"] is True
