# test_stage8_security.py - 8-этап: қауіпсіздік тесттері (HTTP деңгейі: нақты маршруттар мен тәуелділіктер)
import base64
import io
import json
import os
import re
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from app import security
from tests.stage8_helpers import ADMIN, STUDENT, TEACHER, api, case, docx_of, login, make_pdf, upload  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
TXT = ("Республикалық олимпиада дипломы. Ұйымдастырушы: Білім министрлігі. Өткізілген күні мен орны: Астана, 2026. "
       "Деңгейі: республикалық. Қатысушы: Жақсылықова Рабиға. Нәтиже: І орын. Растау: диплом №15. ").encode()

PROTECTED = [
    ("GET", "/api/me"), ("GET", "/api/portfolio/1/file"), ("POST", "/api/portfolio/1/validation/run"),
    ("GET", "/api/portfolio/1/validation"), ("GET", "/api/report/3"), ("GET", "/api/teacher/students"),
    ("GET", "/api/teacher/student/3"), ("GET", "/api/teacher/queue"), ("GET", "/api/teacher/overview"),
    ("GET", "/api/admin/users"), ("GET", "/api/admin/stats"), ("GET", "/api/admin/logs"), ("GET", "/api/admin/weights"),
    ("GET", "/api/admin/ai-settings"), ("GET", "/api/admin/system-params"), ("GET", "/api/practice/me"),
    ("GET", "/api/practice/tasks"), ("GET", "/api/practice/docs/1/file"), ("GET", "/api/validator/requirements"),
    ("GET", "/api/teacher/practice/3"),
]
ADMIN_ONLY = [("GET", "/api/admin/users"), ("GET", "/api/admin/stats"), ("GET", "/api/admin/logs"),
              ("GET", "/api/admin/weights"), ("GET", "/api/admin/ai-settings"), ("GET", "/api/admin/system-params"),
              ("GET", "/api/admin/settings/history"), ("GET", "/api/admin/teachers/2/students")]
STAFF_ONLY = [("GET", "/api/teacher/students"), ("GET", "/api/teacher/student/3"), ("GET", "/api/teacher/queue"),
              ("GET", "/api/teacher/overview"), ("GET", "/api/teacher/practice/3")]


def _b64(d: bytes) -> str:
    return base64.urlsafe_b64encode(d).rstrip(b"=").decode()


def _payload(token):
    return json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))


# ======================================================================= 1. JWT
@case("Қауіпсіздік: JWT", "Токенсіз сұраныс", "Барлық қорғалған маршрут 401 қайтарады")
def test_no_token_401(api, actual):
    bad = [(m, p, api.request(m, p).status_code) for m, p in PROTECTED]
    bad = [b for b in bad if b[2] != 401]
    actual(f"{len(PROTECTED)} маршрут тексерілді, 401 емес: {len(bad)}")
    assert not bad


@case("Қауіпсіздік: JWT", "Қолтаңбасы өзгертілген токен", "401")
def test_tampered_token(api, actual):
    h = login(api, STUDENT)
    tok = h["Authorization"][7:]
    head, payload, sig = tok.split(".")
    for t in (f"{head}.{payload}.{sig[:-2]}AA", f"{head}.{payload}x.{sig}", "a.b.c", "garbage", ""):
        assert api.get("/api/me", headers={"Authorization": "Bearer " + t}).status_code == 401
    actual("5 бүлінген токен: барлығы 401")


@case("Қауіпсіздік: JWT", "Рөлді өзгертіп, басқа кілтпен қол қойылған токен", "401")
def test_forged_role_wrong_key(api, actual):
    h = login(api, STUDENT)
    head, payload, _ = h["Authorization"][7:].split(".")
    data = _payload(h["Authorization"][7:]); data["role"] = "admin"
    p2 = _b64(json.dumps(data).encode())
    import hashlib, hmac
    sig = _b64(hmac.new(b"guessed-key", f"{head}.{p2}".encode(), hashlib.sha256).digest())
    r = api.get("/api/admin/users", headers={"Authorization": f"Bearer {head}.{p2}.{sig}"})
    actual(f"статус {r.status_code}")
    assert r.status_code == 401


@case("Қауіпсіздік: JWT", "Токендегі role=admin (дұрыс кілтпен) студентке әкімші құқығын бермейді",
      "Рөл дерекқордан алынады: 403")
def test_role_claim_not_trusted(api, actual):
    h = login(api, STUDENT)
    head, payload, _ = h["Authorization"][7:].split(".")
    data = _payload(h["Authorization"][7:]); data["role"] = "admin"
    p2 = _b64(json.dumps(data).encode())
    forged = f"{head}.{p2}.{security._sign(f'{head}.{p2}')}"
    r = api.get("/api/admin/users", headers={"Authorization": "Bearer " + forged})
    actual(f"статус {r.status_code}")
    assert r.status_code == 403


@case("Қауіпсіздік: JWT", "alg=none токені", "401")
def test_alg_none(api, actual):
    head = _b64(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    p = _b64(json.dumps({"sub": 1, "role": "admin", "exp": int(time.time()) + 999}).encode())
    r = api.get("/api/admin/users", headers={"Authorization": f"Bearer {head}.{p}."})
    actual(f"статус {r.status_code}")
    assert r.status_code == 401


@case("Қауіпсіздік: JWT", "Мерзімі өткен токен", "401")
def test_expired(api, actual, monkeypatch):
    monkeypatch.setenv("EPORTFOLIO_TOKEN_TTL_HOURS", "-1")
    h = login(api, STUDENT)
    r = api.get("/api/me", headers=h)
    actual(f"статус {r.status_code}")
    assert r.status_code == 401


@case("Қауіпсіздік: JWT", "Тақырып пішімі қате (Bearer жоқ / Basic)", "401")
def test_bad_scheme(api, actual):
    tok = login(api, STUDENT)["Authorization"][7:]
    codes = [api.get("/api/me", headers={"Authorization": v}).status_code for v in (tok, "Basic " + tok, "Bearer")]
    actual(f"статустар {codes}")
    assert codes == [401, 401, 401]


@case("Қауіпсіздік: JWT", "Бұғатталған пайдаланушының токені", "Бұғаттаған сәттен бастап 401")
def test_blocked_token(api, actual):
    hs, ha = login(api, STUDENT), login(api, ADMIN)
    assert api.put("/api/admin/users/3", headers=ha, json={"is_active": False}).status_code == 200
    r = api.get("/api/me", headers=hs)
    actual(f"статус {r.status_code}")
    assert r.status_code == 401


@case("Қауіпсіздік: JWT", "Құпиясөз ауыстырылғаннан кейін ескі токен", "Ескі токен жарамсыз (401), жаңасы жұмыс істейді")
def test_password_change_revokes(api, actual):
    hs, ha = login(api, STUDENT), login(api, ADMIN)
    assert api.put("/api/admin/users/3", headers=ha, json={"password": "newpass77"}).status_code == 200
    old = api.get("/api/me", headers=hs).status_code
    new = api.get("/api/me", headers=login(api, ("student@aogu.kz", "newpass77"))).status_code
    actual(f"ескі токен: {old}, жаңа токен: {new}")
    assert old == 401 and new == 200


@case("Қауіпсіздік: JWT", "Құпиясөзді іріктеу (brute force)", "Қатарынан 5 сәтсіз әрекеттен кейін 429, дұрыс құпиясөз де уақытша бұғатталады")
def test_bruteforce(api, actual):
    codes = [api.post("/api/auth/login", json={"email": "student@aogu.kz", "password": f"wrong{i}"}).status_code
             for i in range(7)]
    ok = api.post("/api/auth/login", json={"email": "student@aogu.kz", "password": "student123"}).status_code
    other = api.post("/api/auth/login", json={"email": "teacher@aogu.kz", "password": "teacher123"}).status_code
    actual(f"сәтсіз әрекеттер: {codes}; кейін дұрыс құпиясөз: {ok}; басқа аккаунт: {other}")
    assert codes[:5] == [401] * 5 and codes[5:] == [429, 429] and ok == 429 and other == 200


@case("Қауіпсіздік: JWT", "Кіру қатесі поштаның бар-жоғын ашпайды", "Белгісіз пошта мен қате құпиясөзге бірдей жауап")
def test_login_enumeration(api, actual):
    a = api.post("/api/auth/login", json={"email": "nobody@aogu.kz", "password": "x12345"})
    b = api.post("/api/auth/login", json={"email": "student@aogu.kz", "password": "x12345"})
    actual(f"{a.status_code} «{a.json()['detail']}» / {b.status_code} «{b.json()['detail']}»")
    assert (a.status_code, a.json()) == (b.status_code, b.json())


@case("Қауіпсіздік: JWT", "Құпиясөз хэшпен сақталады", "PBKDF2 + тұз, ашық мәтін жоқ, бірдей құпиясөздің хэштері әртүрлі")
def test_password_hashing(api, actual):
    api.post("/api/auth/register", json={"full_name": "Тест Студент", "email": "a1@aogu.kz", "password": "same-pass"})
    api.post("/api/auth/register", json={"full_name": "Тест Студент", "email": "a2@aogu.kz", "password": "same-pass"})
    from app.database import connection
    with connection() as c:
        rows = [r[0] for r in c.execute("SELECT password_hash FROM users WHERE email IN ('a1@aogu.kz','a2@aogu.kz')")]
    actual(f"хэш ұзындығы {len(rows[0])}, бірдей ме: {rows[0] == rows[1]}")
    assert len(rows) == 2 and rows[0] != rows[1] and all("same-pass" not in r for r in rows)


# ======================================================================= 2. Рөлдер
@case("Қауіпсіздік: рөлдер", "Студент оқытушы/әкімші маршруттарына", "403")
def test_student_forbidden(api, actual):
    h = login(api, STUDENT)
    codes = {p: api.request(m, p, headers=h).status_code for m, p in ADMIN_ONLY + STAFF_ONLY}
    actual(f"{len(codes)} маршрут: {sorted(set(codes.values()))}")
    assert set(codes.values()) == {403}


@case("Қауіпсіздік: рөлдер", "Оқытушы әкімші маршруттарына", "403")
def test_teacher_forbidden(api, actual):
    h = login(api, TEACHER)
    codes = [api.request(m, p, headers=h).status_code for m, p in ADMIN_ONLY]
    codes.append(api.put("/api/admin/weights", headers=h, json={"science": 1, "olympiad": 1, "project": 1, "social": 1}).status_code)
    codes.append(api.post("/api/admin/users", headers=h, json={"full_name": "Хакер", "email": "h@x.kz", "password": "123456", "role": "admin"}).status_code)
    actual(f"{len(codes)} сұраныс: {sorted(set(codes))}")
    assert set(codes) == {403}


@case("Қауіпсіздік: рөлдер", "Тіркелу кезінде рөл таңдау мүмкін емес", "Әрқашан student рөлі")
def test_register_role_ignored(api, actual):
    r = api.post("/api/auth/register", json={"full_name": "Жаңа Адам", "email": "n@aogu.kz", "password": "123456", "role": "admin"})
    actual(f"рөл: {r.json()['user']['role']}")
    assert r.status_code == 200 and r.json()["user"]["role"] == "student"


@case("Қауіпсіздік: рөлдер", "Оқытушы тағайындалмаған студентке", "403, деректер берілмейді")
def test_teacher_unassigned(api, actual):
    ha = login(api, ADMIN)
    sid = api.post("/api/admin/users", headers=ha, json={"full_name": "Бөтен Студент", "email": "x@aogu.kz", "password": "123456", "role": "student"}).json()["user"]["id"]
    ht = login(api, TEACHER)
    codes = [api.get(p, headers=ht).status_code for p in (f"/api/teacher/student/{sid}", f"/api/teacher/practice/{sid}",
                                                         f"/api/report/{sid}", f"/api/practice/tasks?student_id={sid}")]
    lst = api.get("/api/teacher/students", headers=ht).json()["students"]
    actual(f"статустар {codes}; тізімде бар ма: {any(s['id'] == sid for s in lst)}")
    assert codes == [403] * 4 and not any(s["id"] == sid for s in lst)


@case("Қауіпсіздік: рөлдер", "Студент оқытушы шешімін қоя алмайды", "Мақұлдау/шолу 403, «қабылданды» мәртебесі 403")
def test_student_cannot_decide(api, actual):
    h = login(api, STUDENT)
    pid = upload(api, h, "Олимпиада дипломы", "d.txt", TXT).json()
    from app.database import connection
    with connection() as c:
        pid = c.execute("SELECT id FROM portfolios").fetchone()[0]
    codes = [api.post(f"/api/teacher/portfolio/{pid}/review", headers=h, json={"action": "confirm", "score": 999}).status_code,
             api.post(f"/api/teacher/portfolio/{pid}/validation/review", headers=h, json={"status": "agreed"}).status_code,
             api.post("/api/practice/doc-status", headers=h, json={"doc_no": 1, "status": "accepted"}).status_code]
    actual(f"статустар {codes}")
    assert codes == [403, 403, 403]


@case("Қауіпсіздік: рөлдер", "Студент қабылданған практика құжатының мәртебесін қайтара алмайды",
      "409 (оқытушы шешімі сақталады)")
def test_student_cannot_undo_accept(api, actual):
    hs, ht = login(api, STUDENT), login(api, TEACHER)
    api.post("/api/practice/doc-status", headers=hs, json={"doc_no": 3, "status": "submitted"})
    api.post("/api/practice/doc-status", headers=ht, json={"doc_no": 3, "status": "accepted", "student_id": 3})
    r = api.post("/api/practice/doc-status", headers=hs, json={"doc_no": 3, "status": "draft"})
    st = api.get("/api/practice/me", headers=hs).json()["doc_statuses"]["3"]["status"]
    actual(f"статус {r.status_code}, мәртебе қазір: {st}")
    assert r.status_code == 409 and st == "accepted"


# ======================================================================= 9. Студент деректері басқаларға ашылмайды
@case("Қауіпсіздік: деректер оқшаулығы", "Студент басқа студенттің деректеріне (IDOR)",
      "Файл, тексеру, есеп, практика файлы, тапсырма - 403/404, мазмұны қайтарылмайды")
def test_idor(api, actual):
    ha = login(api, ADMIN)
    api.post("/api/admin/users", headers=ha, json={"full_name": "Екінші Студент", "email": "s2@aogu.kz", "password": "123456", "role": "student"})
    h1, h2 = login(api, STUDENT), login(api, ("s2@aogu.kz", "123456"))
    assert upload(api, h1, "Олимпиада дипломы", "құпия.txt", TXT).status_code == 200
    from app.database import connection
    with connection() as c:
        pid = c.execute("SELECT id FROM portfolios").fetchone()[0]
    tid = api.post("/api/practice/tasks", headers=h1, json={"title": "Жеке тапсырма"}).json()["id"]
    res = {
        "файл": api.get(f"/api/portfolio/{pid}/file", headers=h2),
        "тексеру": api.get(f"/api/portfolio/{pid}/validation", headers=h2),
        "қайта тексеру": api.post(f"/api/portfolio/{pid}/validation/run", headers=h2),
        "қайта жіберу": api.post(f"/api/portfolio/{pid}/resubmit", headers=h2, files={"file": ("a.txt", TXT)}),
        "есеп": api.get("/api/report/3", headers=h2),
        "тапсырма": api.put(f"/api/practice/tasks/{tid}", headers=h2, json={"status": "done"}),
        "тапсырма жою": api.delete(f"/api/practice/tasks/{tid}", headers=h2),
    }
    mine = api.get("/api/me", headers=h2).json()
    tasks = api.get("/api/practice/tasks?student_id=3", headers=h2).json()["tasks"]
    leaked = [k for k, r in res.items() if r.status_code == 200 or b"\xd2\xb0\xd0\xb9\xd1\x8b\xd0\xbc" in r.content]
    actual("; ".join(f"{k}: {r.status_code}" for k, r in res.items()) + f"; өз тізімінде бөтен жетістік: {len(mine['items'])}; бөтен тапсырма: {len(tasks)}")
    assert not leaked and mine["items"] == [] and tasks == []


@case("Қауіпсіздік: деректер оқшаулығы", "Студенттің жауабында құпия өрістер жоқ",
      "password_hash, raw_response, файл жолы қайтарылмайды")
def test_no_sensitive_fields(api, actual):
    h = login(api, STUDENT)
    upload(api, h, "Олимпиада дипломы", "d.txt", TXT)
    text = json.dumps(api.get("/api/me", headers=h).json(), ensure_ascii=False)
    text += json.dumps(api.get("/api/report/3", headers=h).json(), ensure_ascii=False)
    found = [k for k in ("password_hash", "raw_response", "file_path", "uploads/", "secret") if k in text]
    actual(f"табылған: {found or 'жоқ'}")
    assert not found


# ======================================================================= 3-5. Конфигурация және құпиялар
@case("Қауіпсіздік: конфигурация", ".gitignore құпия файлдарды жабады", ".env, .env.*, secret.key, data/, *.db git-ке түспейді")
def test_gitignore(actual):
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
    need = [".env", ".env.*", "secret.key", "data/", "*.db"]
    missing = [n for n in need if n not in gi.split()]
    actual(f"жетіспейтін ереже: {missing or 'жоқ'}")
    assert not missing and "!.env.example" in gi


@case("Қауіпсіздік: конфигурация", ".env.example ішінде нақты кілт жоқ", "Тек орын толтырғыш мәндер")
def test_env_example(actual):
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    key = re.search(r"^GEMINI_API_KEY=(.*)$", text, re.M).group(1).strip()
    sec = re.search(r"^EPORTFOLIO_SECRET=(.*)$", text, re.M).group(1).strip()
    actual(f"GEMINI_API_KEY='{key}', EPORTFOLIO_SECRET='{sec}'")
    assert not key.startswith("AIza") and key in ("", "your_gemini_api_key_here") and sec == ""


@case("Қауіпсіздік: конфигурация", "Кодта құпия кілттер жоқ", "Gemini/Google кілттері, жеке кілттер, токендер табылмайды")
def test_no_secrets_in_code(actual):
    pats = [r"AIza[0-9A-Za-z_\-]{30,}", r"-----BEGIN (RSA |EC )?PRIVATE KEY", r"sk-[A-Za-z0-9]{20,}",
            r"ghp_[A-Za-z0-9]{30,}", r"EPORTFOLIO_SECRET\s*=\s*['\"][^'\"]{8,}"]
    hits = []
    for p in ROOT.rglob("*"):
        if p.is_dir() or any(x in p.parts for x in (".git", "data", "__pycache__", "node_modules")) or p.suffix in (".png", ".jpg", ".docx", ".zip"):
            continue
        if p.name == "test_stage8_security.py":
            continue
        try:
            t = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        hits += [f"{p.relative_to(ROOT)}" for pat in pats if re.search(pat, t)]
    actual(f"тексерілген файлдар: {sum(1 for _ in ROOT.rglob('*'))}, табылған: {hits or 'жоқ'}")
    assert not hits


@case("Қауіпсіздік: конфигурация", "Өндірістік режимнің әдепкі баптаулары", "Swagger өшік, демо-аккаунттар жасалмайды")
def test_production_defaults(monkeypatch, actual):
    from app.config import get_settings
    monkeypatch.setenv("EPORTFOLIO_ENV", "production")
    s = get_settings()
    actual(f"docs={s.enable_docs}, demo={s.seed_demo_users}")
    assert s.enable_docs is False and s.seed_demo_users is False


@case("Қауіпсіздік: конфигурация", "Өндірісте әлсіз JWT кілті", "Қысқа EPORTFOLIO_SECRET (<32 таңба) қабылданбайды")
def test_weak_secret_in_production(monkeypatch, actual):
    monkeypatch.setenv("EPORTFOLIO_ENV", "production")
    monkeypatch.setenv("EPORTFOLIO_SECRET", "123")
    security.reset_secret_cache()
    try:
        security.get_secret()
        actual("кілт қабылданды")
        raised = False
    except RuntimeError as e:
        actual(f"қабылданбады: {e}")
        raised = True
    assert raised


@case("Қауіпсіздік: Gemini кілті", "API кілт мәнін қайтармайды", "ai-settings тек gemini_configured=true көрсетеді")
def test_key_not_in_api(api, monkeypatch, actual):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTEST-SECRET-KEY-1234567890abcdef")
    h = login(api, ADMIN)
    body = api.get("/api/admin/ai-settings", headers=h).text + api.get("/api/admin/system-params", headers=h).text
    actual(f"gemini_configured={'true' in body}, кілт жауапта бар ма: {'AIzaSy' in body}")
    assert "AIzaSy" not in body and "TEST-SECRET" not in body


@case("Қауіпсіздік: Gemini кілті", "Кілт логқа және әкімші журналына түспейді",
      "Gemini қатесінің мәтінінде кілт болса да, логта жасырылады (***)")
def test_key_not_in_logs(api, monkeypatch, actual):
    from app import state
    from app.config import get_settings
    from app.logging_setup import setup_logging
    import logging
    key = "AIzaSyLEAK-0123456789-abcdefghijklmnop"
    monkeypatch.setenv("GEMINI_API_KEY", key)
    lg = logging.getLogger("eportfolio")
    for hnd in list(lg.handlers):
        lg.removeHandler(hnd)
    lg._ep_configured = False
    setup_logging(get_settings())
    from app.services.document_validator import DocumentValidator

    def boom(system, prompt):
        raise RuntimeError(f"400 API key not valid: https://generativelanguage.googleapis.com/v1/models?key={key}")
    state.set_validator(DocumentValidator(llm_call=boom))
    h = login(api, STUDENT)
    upload(api, h, "Олимпиада дипломы", "d.txt", TXT)
    for hnd in lg.handlers:
        hnd.flush()
    log_text = (get_settings().log_dir / "app.log").read_text(encoding="utf-8")
    admin_logs = api.get("/api/admin/logs?lines=500", headers=login(api, ADMIN)).text
    actual(f"лог файлында кілт: {key in log_text}; әкімші журналында: {key in admin_logs}; 'Validator' жазбасы бар: {'Validator' in log_text}")
    for hnd in list(lg.handlers):
        lg.removeHandler(hnd); hnd.close()
    lg._ep_configured = False
    assert "Validator" in log_text and key not in log_text and key not in admin_logs


# ======================================================================= 6. SQL Injection
@case("Қауіпсіздік: SQL injection", "SQL инъекция жолдары", "Кіру сәтсіз, сүзгілер бос нәтиже береді, 500 қатесі жоқ, кестелер бүтін")
def test_sql_injection(api, actual):
    payloads = ["' OR '1'='1", "student@aogu.kz'--", "x'; DROP TABLE users;--", "1 UNION SELECT password_hash FROM users"]
    codes = [api.post("/api/auth/login", json={"email": p, "password": p}).status_code for p in payloads]
    ha, ht = login(api, ADMIN), login(api, TEACHER)
    other = []
    for p in payloads:
        q = p.replace("'", "%27").replace(" ", "%20").replace(";", "%3B")
        other += [api.get(f"/api/admin/users?q={q}", headers=ha), api.get(f"/api/teacher/students?group={q}", headers=ht),
                  api.get(f"/api/admin/settings/history?key={q}", headers=ha), api.get(f"/api/teacher/queue?kind={q}", headers=ht),
                  api.get(f"/api/admin/users?role={q}", headers=ha)]
    leaked = [r for r in other if r.status_code == 200 and "password_hash" in r.text]
    errors500 = [r for r in other if r.status_code >= 500]
    users = len(api.get("/api/admin/users", headers=ha).json()["users"])
    actual(f"кіру статустары {sorted(set(codes))}; сүзгі сұраныстары: {len(other)}, 500: {len(errors500)}, ағып кету: {len(leaked)}; пайдаланушылар саны: {users}")
    assert set(codes) == {401} and not errors500 and not leaked and users == 3


@case("Қауіпсіздік: SQL injection", "Дерекқор сұраныстары параметрленген", "Пайдаланушы мәні f-жолмен SQL-ге қосылмайды")
def test_sql_static_scan(actual):
    risky = []
    for p in (ROOT / "app").rglob("*.py"):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"execute\(\s*f[\"']", line) and not re.search(r"PRAGMA|ALTER TABLE|\{sets\}|\{order\}|\{scope\}|\{marks\}|\{sub\}", line):
                risky.append(f"{p.name}:{i}")
    actual(f"тексерілмеген f-жол SQL: {risky or 'жоқ'} (кесте/баған атаулары тек ақ тізімнен)")
    assert not risky


# ======================================================================= 7-8. Файл жүктеу
@case("Қауіпсіздік: файл жүктеу", "Рұқсат етілмеген түрлер",
      ".exe, .html, .svg, .php, .js, .pdf-ке ұқсатылған .exe - 415")
def test_upload_types(api, actual):
    h = login(api, STUDENT)
    cases = {"virus.exe": b"MZ\x90\x00", "page.html": b"<script>alert(1)</script>", "img.svg": b"<svg onload=alert(1)>",
             "shell.php": b"<?php system($_GET[c]); ?>", "a.js": b"alert(1)", "fake.pdf": b"MZ\x90\x00fake",
             "fake.docx": b"%PDF-1.4", "fake.png": b"GIF89a", "a.txt": b"MZ\x00\x00\x00binary"}
    codes = {n: upload(api, h, "Тест", n, c).status_code for n, c in cases.items()}
    actual(", ".join(f"{n}: {c}" for n, c in codes.items()))
    assert set(codes.values()) == {415}


@case("Қауіпсіздік: файл жүктеу", "Файл көлемі", ">10 МБ - 413, бос файл - 400")
def test_upload_size(api, actual):
    h = login(api, STUDENT)
    big = upload(api, h, "Үлкен", "big.txt", b"a" * (10 * 1024 * 1024 + 1)).status_code
    empty = upload(api, h, "Бос", "e.txt", b"").status_code
    actual(f"үлкен: {big}, бос: {empty}")
    assert big == 413 and empty == 400


@case("Қауіпсіздік: файл жүктеу", "Жүктеу кезінде шектен артық оқылмайды", "Сервер 10 МБ + 1 байттан артық оқымайды (жадты толтыру шабуылы)")
def test_upload_bounded_read(api, actual):
    from tests.http_harness import real_fastapi_available
    if real_fastapi_available():
        pytest.skip("нақты FastAPI-да тексерілмейді (stub режимінде ғана)")
    from fastapi import UploadFile
    from app.routers import portfolio
    from app.services import extractor
    reads = []

    class Spy(io.BytesIO):
        def read(self, n=-1):
            reads.append(n)
            return super().read(n)
    from app.database import connection
    with connection() as c:
        stu = dict(c.execute("SELECT * FROM users WHERE id=3").fetchone())
    for fn, kw in ((portfolio.upload_artifact, {"title": "x", "description_text": ""}),
                   (portfolio.resubmit, {"portfolio_id": 999})):
        try:
            fn(file=UploadFile(Spy(b"a" * 100), "a.txt"), user=stu, **kw)
        except Exception:
            pass
    actual(f"read() аргументтері: {reads}")
    assert reads and all(n is not None and 0 < n <= extractor.MAX_SIZE + 1 for n in reads)


@case("Қауіпсіздік: файл жүктеу", "Файл атауындағы жол (path traversal)", "Файл тек uploads қалтасында сақталады, атау тазартылады")
def test_upload_traversal(api, actual):
    h = login(api, STUDENT)
    r = upload(api, h, "Диплом", "../../../etc/passwd.txt", TXT)
    from app.config import get_settings
    from app.database import connection
    with connection() as c:
        path = Path(c.execute("SELECT file_path FROM artifacts").fetchone()[0]).resolve()
    up = get_settings().upload_dir.resolve()
    actual(f"статус {r.status_code}, сақталған: {path.name}, uploads ішінде: {up in path.parents}")
    assert r.status_code == 200 and path.parent == up and "/" not in path.name and "\\" not in path.name


@case("Қауіпсіздік: файл жүктеу", "DOCX zip-бомба", "Тым үлкен ішкі XML оқылмайды (мәтін бос), сервер құламайды")
def test_docx_zip_bomb(actual):
    from app.services import extractor
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        z.writestr("word/document.xml", f"<w:document xmlns:w='{w}'><w:body><w:p><w:r><w:t>"
                   + "ab " * (14 * 1024 * 1024) + "</w:t></w:r></w:p></w:body></w:document>")
    data = buf.getvalue()
    t = time.perf_counter()
    text = extractor.extract_text(".docx", data)
    dt = time.perf_counter() - t
    actual(f"сығылған {len(data) // 1024} КБ -> ашылғанда 40 МБ; нәтиже ұзындығы {len(text)}; уақыт {dt:.2f} с")
    assert text == "" and dt < 1.0


@case("Қауіпсіздік: файл жүктеу", "Жүктелген файл қауіпсіз түрде қайтарылады", "Тек иесі/оқытушы/әкімші; attachment ретінде")
def test_download_disposition(api, actual):
    h = login(api, STUDENT)
    upload(api, h, "Олимпиада дипломы", "d.txt", TXT)
    r = api.get("/api/portfolio/1/file", headers=h)
    cd = r.headers.get("content-disposition", "")
    actual(f"статус {r.status_code}, {cd[:60]}")
    assert r.status_code == 200 and cd.startswith("attachment") and r.content == TXT


# ======================================================================= 10. Қате хабарламалары
@case("Қауіпсіздік: қате хабарламалары", "Күтпеген қате", "500 және жалпы хабарлама; ішкі мәлімет (жол, SQL, traceback) жоқ")
def test_unhandled_error_generic(api, monkeypatch, actual):
    from app.services import portfolio_service
    h = login(api, STUDENT)

    def boom(*a, **k):
        raise RuntimeError("sqlite3 /home/secret/data/eportfolio.db: SELECT password_hash FROM users")
    monkeypatch.setattr(portfolio_service, "summary_for", boom)
    r = api.get("/api/me", headers=h)
    actual(f"статус {r.status_code}: «{r.json()['detail']}»")
    assert r.status_code == 500 and "/home" not in r.text and "password_hash" not in r.text and "Traceback" not in r.text


@case("Қауіпсіздік: қате хабарламалары", "Жарамсыз деректерде 500 емес, түсінікті 400",
      "Қате күн, ұзын өрістер, жарамсыз JSON бөлімдері - 4xx, техникалық мәлімет жоқ")
def test_bad_input_not_500(api, actual):
    h = login(api, STUDENT)
    rs = {
        "күн": api.post("/api/practice/profile", headers=h, json={"start_date": "2026-13-45", "end_date": "abc"}),
        "күнделік": api.post("/api/practice/diary", headers=h, json={"work_date": "2026-02-30", "entry_text": "x"}),
        "ұзын аты": api.post("/api/auth/register", json={"full_name": "А" * 100000, "email": "long@aogu.kz", "password": "123456"}),
        "ұзын құпиясөз": api.post("/api/auth/register", json={"full_name": "Ұзын Құпия", "email": "lp@aogu.kz", "password": "p" * 100000}),
        "пошта": api.post("/api/auth/register", json={"full_name": "Қате Пошта", "email": "a@b", "password": "123456"}),
        "ұзын атау": upload(api, h, "Т" * 5000, "d.txt", TXT),
    }
    broken = api.post("/api/practice/profile", headers=h, json={"main_sections": "{not json"})
    me = api.get("/api/practice/me", headers=h)
    codes = {k: r.status_code for k, r in rs.items()}
    actual(", ".join(f"{k}: {c}" for k, c in codes.items()) + f"; бүлінген JSON бөлімдер: {broken.status_code} -> "
           f"{me.json()['main_sections']}; практика беті: {me.status_code}")
    assert all(400 <= c < 500 for c in codes.values()) and me.status_code == 200
    assert broken.status_code == 200 and me.json()["main_sections"] == []    # 1-5 этаптағы мінез-құлық сақталды


@case("Қауіпсіздік: веб", "HTTP қауіпсіздік тақырыптары", "nosniff, X-Frame-Options DENY, CSP, Referrer-Policy")
def test_security_headers(api, actual):
    from tests.http_harness import real_fastapi_available
    hdrs = getattr(security, "SECURITY_HEADERS", {})
    main_src = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    if real_fastapi_available():
        r = api.get("/")
        got = {k: r.headers.get(k) for k in hdrs}
        actual(f"нақты жауап тақырыптары: {got}")
        assert all(got.values())
    actual(f"SECURITY_HEADERS: {sorted(hdrs)}; main.py қолданады: {'SECURITY_HEADERS' in main_src}")
    assert {"X-Content-Type-Options", "X-Frame-Options", "Content-Security-Policy", "Referrer-Policy"} <= set(hdrs)
    assert hdrs["X-Content-Type-Options"] == "nosniff" and "frame-ancestors 'none'" in hdrs["Content-Security-Policy"]
    assert "SECURITY_HEADERS" in main_src


@case("Қауіпсіздік: веб", "XSS: сақталған зиянды мәтін интерфейсте орындалмайды",
      "Атау, пікір, тапсырма, практика өрістеріндегі <img onerror> / <script> мәтін ретінде көрінеді")
def test_stored_xss(api, actual):
    pw = pytest.importorskip("playwright.sync_api")
    from tests.test_practice_docs_12 import _launch
    X = '<img src=x onerror="window.__xss=(window.__xss||0)+1">'
    hs, ht, ha = login(api, STUDENT), login(api, TEACHER), login(api, ADMIN)
    upload(api, hs, "Диплом " + X, "x" + "<b>.txt", TXT, desc=X)
    api.post("/api/teacher/portfolio/1/review", headers=ht, json={"action": "revise", "comment": X})
    api.post("/api/practice/profile", headers=hs, json={"org_name": X, "faculty": X, "intro_text": X,
                                                         "start_date": "2026-01-12", "end_date": "2026-01-13"})
    api.post("/api/practice/diary", headers=hs, json={"work_date": "2026-01-12", "entry_text": X})
    api.post("/api/practice/tasks", headers=ht, json={"title": X, "description": X, "student_id": 3})
    api.post("/api/admin/users", headers=ha, json={"full_name": "Хакер " + X, "email": "xss@aogu.kz", "password": "123456", "role": "student", "group_name": X})
    BASE = "http://eportfolio.test"
    html = (ROOT / "static" / "index.html").read_bytes()

    def route(r):
        req = r.request
        path = req.url.replace(BASE, "")
        body = json.loads(req.post_data) if req.post_data and "json" in (req.headers.get("content-type") or "") else None
        res = api.request(req.method, path, headers={"Authorization": req.headers.get("authorization", "")}, json=body)
        r.fulfill(status=res.status_code, body=res.content, headers={"content-type": "application/json"})
    with pw.sync_playwright() as p:
        b = _launch(p)
        pg = b.new_page()
        pg.on("dialog", lambda d: d.dismiss())
        pg.route(f"{BASE}/api/**", route)
        pg.route(f"{BASE}/", lambda r: r.fulfill(status=200, body=html, headers={"content-type": "text/html; charset=utf-8"}))
        visited, fired = [], 0
        for who, steps in ((hs, ["boot()", "openValidation(valItems[0].id)", "closeValidation(); prSwitchAppMode('practice')",
                                 "prSwitchTab('tasks')", "prSwitchTab('diary')", "prSwitchTab('profile')", "prPreviewDoc(1)"]),
                           (ht, ["boot()", "openStudent(3)", "loadPracticeFor(3)", "teacherTab('queue')"]),
                           (ha, ["boot()", "teacherTab('users')", "teacherTab('stats')", "teacherTab('students')", "printReport(3)"])):
            pg.goto(BASE + "/")
            pg.evaluate(f"t => {{ token = t; localStorage.setItem('ep_token', t); }}", who["Authorization"][7:])
            for s in steps:
                try:
                    pg.evaluate(s)
                except Exception:
                    pass
                pg.wait_for_timeout(300)
                visited.append(s)
            fired += pg.evaluate("window.__xss || 0")     # бет ауыспай тұрып санаймыз
        # бақылау: детектордың өзі жұмыс істейтінін тексереміз (қорғалмаған енгізу міндетті түрде іске қосылады)
        pg.evaluate("h => document.body.insertAdjacentHTML('beforeend', h)", X)
        pg.wait_for_timeout(300)
        control = pg.evaluate("window.__xss || 0")
        b.close()
    actual(f"{len(visited)} бет/әрекет ашылды; зиянды код орындалған саны: {fired}; бақылау енгізуі іске қосылды: {control == 1}")
    assert fired == 0 and control == 1


def wait(pg, fn, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if pg.evaluate(fn):
            return
        pg.wait_for_timeout(100)
    raise AssertionError("күту уақыты бітті: " + fn)


@case("Қауіпсіздік: веб", "CSP интерфейсті бұзбайды",
      "CSP тақырыбымен кіру, студент/практика (12 құжат генераторы, ZIP), оқытушы беттері қатесіз; CSP бұзушылығы 0")
def test_csp_does_not_break_ui(api, actual):
    pw = pytest.importorskip("playwright.sync_api")
    from tests.test_practice_docs_12 import _launch
    from tests.practice_fixtures import FULL_PROFILE
    BASE = "http://eportfolio.test"
    html = (ROOT / "static" / "index.html").read_bytes()
    hs = login(api, STUDENT)
    api.post("/api/practice/profile", headers=hs, json=FULL_PROFILE)
    upload(api, hs, "Олимпиада дипломы", "d.txt", TXT)

    def route(r):
        req = r.request
        body = json.loads(req.post_data) if req.post_data and "json" in (req.headers.get("content-type") or "") else None
        res = api.request(req.method, req.url.replace(BASE, ""), headers={"Authorization": req.headers.get("authorization", "")}, json=body)
        r.fulfill(status=res.status_code, body=res.content, headers={"content-type": "application/json", **security.SECURITY_HEADERS})
    with pw.sync_playwright() as p:
        b = _launch(p)
        pg = b.new_page(accept_downloads=True)
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None)
        pg.route(f"{BASE}/api/**", route)
        pg.route(f"{BASE}/", lambda r: r.fulfill(status=200, body=html, headers={"content-type": "text/html; charset=utf-8", **security.SECURITY_HEADERS}))
        pg.goto(BASE + "/")
        pg.evaluate("() => { window.__csp = 0; document.addEventListener('securitypolicyviolation', () => window.__csp++); }")
        pg.fill("#email", STUDENT[0]); pg.fill("#password", STUDENT[1]); pg.click("#authBtn")
        wait(pg, "() => document.querySelector('#myItems table') !== null")   # wait_for_function eval қолданады - CSP оған тыйым салады
        pg.evaluate("() => { openValidation(valItems[0].id); closeValidation(); prSwitchAppMode('practice'); }")
        wait(pg, "() => document.querySelectorAll('#prDocsGrid .card').length === 12")
        with pg.expect_download() as dl:
            pg.evaluate("() => { prDownloadAllZip(); }")
        size = Path(dl.value.path()).stat().st_size
        pg.evaluate("() => { prPreviewDoc(4); }")
        pg.wait_for_timeout(400)
        violations = pg.evaluate("() => window.__csp")
        b.close()
    actual(f"ZIP {size // 1024} КБ жүктелді; CSP бұзушылығы: {violations}; JS қателері: {errors or 'жоқ'}")
    assert violations == 0 and not errors and size > 50_000
