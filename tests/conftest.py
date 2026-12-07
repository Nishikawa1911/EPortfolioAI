# conftest.py - әр тест оқшау data/ қалтасымен және тіркелмеген орта айнымалыларымен жұмыс істейді
import pytest

from app import security


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    for var in ("EPORTFOLIO_ENV", "EPORTFOLIO_SEED_DEMO", "EPORTFOLIO_ENABLE_DOCS", "EPORTFOLIO_DB_PATH",
                "EPORTFOLIO_TOKEN_TTL_HOURS", "GEMINI_API_KEY", "GEMINI_MODEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("EPORTFOLIO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EPORTFOLIO_SECRET", "test-secret-key")
    security.reset_secret_cache()
    from app.services import auth_service
    auth_service.reset_login_throttle()      # 8-этап: кіру әрекеттерінің санағышы тесттер арасында ағып кетпесін
    from app import state
    state.set_validator(None)
    yield
    security.reset_secret_cache()
    auth_service.reset_login_throttle()
    state.set_validator(None)
    from app.services.ai_evaluator import PortfolioAIEvaluator   # әкімші бонус параметрлері тесттер арасында ағып кетпесін
    PortfolioAIEvaluator.bonus_step, PortfolioAIEvaluator.bonus_max = 5.0, 15.0


@pytest.fixture
def db(isolated_env):
    """Демо-аккаунттары бар таза дерекқор. Қайтарады: connection()."""
    from app.database import connection, init_db
    init_db()
    with connection() as conn:
        yield conn


@pytest.fixture
def evaluator(db):
    from app import state
    return state.init_evaluator()


def user_by_email(conn, email):
    return dict(conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone())


@pytest.fixture
def admin(db):
    return user_by_email(db, "admin@aogu.kz")


@pytest.fixture
def teacher(db):
    return user_by_email(db, "teacher@aogu.kz")


@pytest.fixture
def student(db):
    return user_by_email(db, "student@aogu.kz")


# ---------------------------------------------------------------- 8-этап: тест есебі (атауы, күтілетін, нақты, PASS/FAIL)
# Тестті @pytest.mark.case("Бөлім", "Тест атауы", "Күтілетін нәтиже") деп белгілеңіз, нақты нәтижені
# actual("...") арқылы жазыңыз. EPORTFOLIO_TEST_REPORT=path.json берілсе, нәтижелер файлға жазылады.
_CASES = []


@pytest.fixture
def actual(request):
    notes = []
    request.node._actual_notes = notes
    return notes.append


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    mark = item.get_closest_marker("case")
    if mark is None:
        return
    if rep.when == "call" or (rep.when == "setup" and rep.outcome != "passed"):
        notes = getattr(item, "_actual_notes", [])
        if rep.passed:
            status, real = "PASS", "; ".join(notes) or "Күтілгендей"
        elif rep.skipped:
            status, real = "SKIP", str(rep.longrepr[-1]) if isinstance(rep.longrepr, tuple) else "өткізілді"
        else:
            msg = rep.longrepr.reprcrash.message if hasattr(rep.longrepr, "reprcrash") and rep.longrepr.reprcrash else str(rep.longrepr)
            status, real = "FAIL", ("; ".join(notes) + " | " if notes else "") + msg.splitlines()[0][:300]
        section, name, expected = mark.args
        _CASES.append({"id": item.nodeid, "section": section, "name": name, "expected": expected,
                       "actual": real, "status": status})


def pytest_sessionfinish(session):
    import json
    import os
    path = os.environ.get("EPORTFOLIO_TEST_REPORT")
    if path and _CASES:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(_CASES, f, ensure_ascii=False, indent=1)
