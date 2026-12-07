# test_dashboards.py - 4-этап: Teacher/Admin dashboard (рұқсат шектеулері, шешімдер, тарих, әкімші функциялары)
import json
import sqlite3

import pytest

from app import state
from app.errors import AppError
from app.services import access, admin_service as adm, auth_service, portfolio_service as ps, practice_service as pr
from app.services import validation_service as vs
from app.services.document_validator import DocumentValidator
from tests.conftest import user_by_email

TXT = "Республикалық ғылыми конференцияда баяндама жасадым, мақала жарияланды. ".encode() * 5
TXT2 = "Халықаралық олимпиадада жүлделі орын алдым, диплом тапсырылды. ".encode() * 6


def upload(db, evaluator, user, title="Мақала", name="a.txt", content=TXT, validator=None):
    return ps.create_portfolio_item(db, evaluator, user["id"], title, "", name, content, validator=validator)


def pid_of(db, title=None):
    return db.execute("SELECT id FROM portfolios ORDER BY id DESC LIMIT 1").fetchone()["id"]


@pytest.fixture
def student2(db):
    return adm.create_user(db, 1, "Екінші Студент", "s2@aogu.kz", "secret1", "student", "ЕТБҚ-32")


@pytest.fixture
def teacher2(db):
    return adm.create_user(db, 1, "Басқа Оқытушы", "t2@aogu.kz", "secret1", "teacher")


# ======================================================================= оқытушы: рұқсат аясы
def test_demo_teacher_is_assigned_to_demo_student(db, teacher, student):
    assert access.assigned_student_ids(db, teacher["id"]) == {student["id"]}


def test_teacher_sees_only_assigned_students(db, teacher, teacher2, student, student2):
    adm.set_assignments(db, 1, teacher2["id"], [student2["id"]])
    totals = ps.all_student_totals(db)
    mine = ps.filter_students_by_group(totals, "", access.assigned_student_ids(db, teacher["id"]))
    theirs = ps.filter_students_by_group(totals, "", access.assigned_student_ids(db, teacher2["id"]))
    assert [t["id"] for t in mine] == [student["id"]] and [t["id"] for t in theirs] == [student2["id"]]
    assert len(ps.filter_students_by_group(totals, "", None)) == 2        # әкімші: барлығы


def test_access_rules_matrix(db, admin, teacher, teacher2, student, student2):
    access.require_student_access(db, admin, student2["id"])
    access.require_student_access(db, teacher, student["id"])
    for who, target, code in ((teacher, student2["id"], 403), (teacher2, student["id"], 403),
                              (teacher, 9999, 404), (student, student2["id"], 403)):
        with pytest.raises(AppError) as e:
            access.require_student_access(db, who, target)
        assert e.value.status_code == code, (who["role"], target)


def test_portfolio_access_hides_foreign_items(db, evaluator, teacher2, student, teacher):
    upload(db, evaluator, student)
    pid = pid_of(db)
    assert access.require_portfolio_access(db, teacher, pid)["id"] == pid
    with pytest.raises(AppError) as e:
        access.require_portfolio_access(db, teacher2, pid)
    assert e.value.status_code == 403
    other = {"id": 99, "role": "student"}
    with pytest.raises(AppError) as e:
        access.require_portfolio_access(db, other, pid)
    assert e.value.status_code == 404                                    # студентке бөтен жетістіктің бары ашылмайды


def test_validation_service_respects_teacher_scope(db, evaluator, teacher2, student):
    upload(db, evaluator, student, validator=DocumentValidator())
    pid = pid_of(db)
    with pytest.raises(AppError) as e:
        vs.get_validation(db, pid, teacher2)
    assert e.value.status_code == 403
    with pytest.raises(AppError):
        vs.student_rerun(db, DocumentValidator(), pid, teacher2)


def test_practice_scope_for_teacher(db, teacher, teacher2, student):
    pr.save_diary_entry(db, teacher, "2026-12-07", None, True, "Жақсы", student["id"])          # тағайындалған: рұқсат
    with pytest.raises(AppError) as e:
        pr.save_diary_entry(db, teacher2, "2026-12-07", None, True, "x", student["id"])
    assert e.value.status_code == 403
    with pytest.raises(AppError):
        pr.save_doc_status(db, teacher2, 1, "accepted", "x", student["id"])
    with pytest.raises(AppError):
        pr.teacher_view(db, student["id"], teacher2)
    assert pr.teacher_view(db, student["id"], teacher)["student"]["id"] == student["id"]


# ======================================================================= оқытушы шешімдері, тарих
def test_confirm_keeps_gemini_and_teacher_scores_separate(db, evaluator, teacher, student):
    upload(db, evaluator, student, validator=DocumentValidator())
    pid = pid_of(db)
    before = db.execute("SELECT * FROM document_validations").fetchone()
    ai = db.execute("SELECT ai_score FROM portfolios").fetchone()["ai_score"]
    ps.review_portfolio(db, pid, "confirm", ai + 7, "Түзетілді", teacher["id"])
    p = db.execute("SELECT * FROM portfolios").fetchone()
    assert p["ai_score"] == ai and p["teacher_score"] == ai + 7 and p["status"] == "confirmed"
    after = db.execute("SELECT * FROM document_validations").fetchone()
    assert dict(before) == dict(after)                                   # Validator нәтижесі өзгермеді


def test_revise_requires_comment_and_sets_status(db, evaluator, teacher, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    for bad in ("", "   "):
        with pytest.raises(AppError) as e:
            ps.review_portfolio(db, pid, "revise", None, bad, teacher["id"])
        assert e.value.status_code == 400
    ps.review_portfolio(db, pid, "revise", None, "Әдебиеттер тізімін қосыңыз", teacher["id"])
    p = db.execute("SELECT * FROM portfolios").fetchone()
    assert p["status"] == "revision" and p["teacher_comment"].startswith("Әдебиет")
    s = ps.summary_for(db, student["id"])
    assert s["items"][0]["status"] == "revision" and s["total_rating"] > 0   # рейтингті бұзбайды


def test_review_history_records_every_decision(db, evaluator, teacher, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    ps.review_portfolio(db, pid, "revise", None, "Түзетіңіз", teacher["id"])
    ps.review_portfolio(db, pid, "confirm", 55.5, "Жарайсың", teacher["id"])
    ps.review_portfolio(db, pid, "reject", None, "Жалған", teacher["id"])
    h = ps.review_history(db, student["id"])
    assert [x["action"] for x in h] == ["rejected", "confirmed", "revision"]      # жаңасы алдымен
    assert h[1]["teacher_score"] == 55.5 and h[1]["final_score"] == 55.5 and h[0]["final_score"] == 0
    assert h[0]["reviewer"] == teacher["full_name"] and h[2]["title"] == "Мақала"


def test_unknown_action_still_rejected(db, evaluator, teacher, student):
    upload(db, evaluator, student)
    with pytest.raises(AppError) as e:
        ps.review_portfolio(db, pid_of(db), "delete", None, "", teacher["id"])
    assert e.value.status_code == 400


def test_resubmit_flow(db, evaluator, teacher, student, tmp_path):
    upload(db, evaluator, student)
    pid = pid_of(db)
    with pytest.raises(AppError) as e:                                   # 'revision' емес болса - тыйым
        ps.resubmit_portfolio(db, evaluator, student["id"], pid, "n.txt", TXT2)
    assert e.value.status_code == 409
    ps.review_portfolio(db, pid, "revise", None, "Файлды ауыстырыңыз", teacher["id"])
    old_path = db.execute("SELECT file_path FROM artifacts").fetchone()["file_path"]
    with pytest.raises(AppError) as e:                                   # басқа студент ауыстыра алмайды
        ps.resubmit_portfolio(db, evaluator, student["id"] + 50, pid, "n.txt", TXT2)
    assert e.value.status_code == 404
    out = ps.resubmit_portfolio(db, evaluator, student["id"], pid, "new.txt", TXT2, validator=DocumentValidator())
    assert out["status"] == "success" and out["validation"] is not None
    p = db.execute("SELECT * FROM portfolios").fetchone()
    a = db.execute("SELECT * FROM artifacts").fetchone()
    assert p["status"] == "pending" and p["teacher_score"] is None and a["file_name"] == "new.txt"
    assert a["file_path"] != old_path and not __import__("os").path.exists(old_path)
    assert ps.review_history(db, student["id"])[0]["action"] == "resubmitted"
    assert db.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 1


def test_resubmit_duplicate_and_bad_file(db, evaluator, teacher, student, student2):
    upload(db, evaluator, student2, title="Басқа", content=TXT2)
    upload(db, evaluator, student)
    pid = pid_of(db)
    ps.review_portfolio(db, pid, "revise", None, "x", teacher["id"])
    with pytest.raises(AppError) as e:
        ps.resubmit_portfolio(db, evaluator, student["id"], pid, "dup.txt", TXT2)
    assert e.value.status_code == 409
    with pytest.raises(AppError) as e:
        ps.resubmit_portfolio(db, evaluator, student["id"], pid, "evil.exe", b"MZ")
    assert e.value.status_code == 415
    assert db.execute("SELECT status FROM portfolios WHERE id=?", (pid,)).fetchone()["status"] == "revision"


# ======================================================================= құжатты жүктеп алу
def test_artifact_file_download_and_path_safety(db, evaluator, student, tmp_path):
    upload(db, evaluator, student, name="есеп.txt")
    pid = pid_of(db)
    path, name = ps.artifact_file(db, pid)
    assert path.read_bytes() == TXT and name == "есеп.txt"
    outside = tmp_path / "secret.txt"
    outside.write_text("құпия")
    db.execute("UPDATE artifacts SET file_path=?", (str(outside),)); db.commit()
    with pytest.raises(AppError) as e:
        ps.artifact_file(db, pid)
    assert e.value.status_code == 404                                    # uploads/-тан тыс файл берілмейді
    db.execute("UPDATE artifacts SET file_path=?", (str(path.parent / ".." / ".." / "secret.txt"),)); db.commit()
    with pytest.raises(AppError):
        ps.artifact_file(db, pid)


# ======================================================================= салмақ және сапа коэффициенті
def set_quality(db, pid, q):
    db.execute("UPDATE portfolios SET quality_factor=? WHERE id=?", (q, pid)); db.commit()


def test_weights_change_keeps_quality_factor_and_teacher_score(db, evaluator, teacher, admin, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    set_quality(db, pid, 0.5)
    ps.review_portfolio(db, pid, "confirm", 77, "ok", teacher["id"])
    adm.apply_weights(db, evaluator, {"science": 0.5, "olympiad": 0.2, "project": 0.2, "social": 0.1}, admin["id"])
    p = db.execute("SELECT * FROM portfolios").fetchone()
    expected = evaluator.compute_score(p["category"], p["level"], p["completeness"], 0.5)
    assert p["ai_score"] == expected and p["quality_factor"] == 0.5
    assert expected < evaluator.compute_score(p["category"], p["level"], p["completeness"], 1.0)   # 1.0-ге түспеген
    assert p["teacher_score"] == 77 and p["status"] == "confirmed"
    assert db.execute("SELECT score FROM ai_evaluations").fetchone()["score"] == expected


def test_ai_params_validation_and_effect(db, evaluator, admin, student):
    upload(db, evaluator, student)
    set_quality(db, pid_of(db), 0.8)
    base = {"level_multipliers": {"university": 1.0, "regional": 1.2, "republican": 1.5, "international": 2.0},
            "bonus_step": 5, "bonus_max": 15}
    for bad in (dict(base, bonus_step=-1), dict(base, bonus_max=500),
                dict(base, level_multipliers={"university": 1.0}),
                dict(base, level_multipliers=dict(base["level_multipliers"], university=9)),
                {"level_multipliers": "x", "bonus_step": 1, "bonus_max": 1}):
        with pytest.raises(AppError) as e:
            adm.validate_ai_params(bad)
        assert e.value.status_code == 400
    p0 = db.execute("SELECT * FROM portfolios").fetchone()
    new = dict(base, level_multipliers=dict(base["level_multipliers"], **{p0["level"]: 3.0}), bonus_step=7, bonus_max=20)
    adm.apply_ai_params(db, evaluator, new, admin["id"])
    p1 = db.execute("SELECT * FROM portfolios").fetchone()
    assert p1["ai_score"] == evaluator.compute_score(p0["category"], p0["level"], p0["completeness"], 0.8)
    assert p1["quality_factor"] == 0.8 and p1["ai_score"] != p0["ai_score"]
    assert type(evaluator).diversity_bonus(["science", "social", "project"]) == 14.0     # 7*2
    state.init_evaluator()                                               # параметрлер дерекқордан қайта оқылады
    assert state.get_evaluator().level_multipliers[p0["level"]] == 3.0
    assert type(evaluator).diversity_bonus(["science", "social", "project", "olympiad"]) == 20.0   # max 20


def test_ai_settings_view_never_exposes_key(db, evaluator, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET-KEY-VALUE")
    view = adm.ai_settings_view(evaluator)
    assert view["gemini_configured"] is True and "SECRET-KEY-VALUE" not in json.dumps(view)


# ======================================================================= әкімші: пайдаланушылар
def test_create_user_validations(db, admin):
    u = adm.create_user(db, admin["id"], "Жаңа Оқытушы", "NEW@x.kz", "secret1", "teacher")
    assert u["email"] == "new@x.kz" and u["role"] == "teacher" and u["is_active"] is True
    assert "password_hash" not in u
    for args, code in ((("Ab", "a@b.kz", "secret1", "student"), 400), (("Valid Name", "bad", "secret1", "student"), 400),
                       (("Valid Name", "a@b.kz", "123", "student"), 400), (("Valid Name", "a@b.kz", "secret1", "boss"), 400),
                       (("Valid Name", "NEW@x.kz", "secret1", "student"), 409)):
        with pytest.raises(AppError) as e:
            adm.create_user(db, admin["id"], *args)
        assert e.value.status_code == code, args
    assert auth_service.login(db, "new@x.kz", "secret1")["user"]["role"] == "teacher"


def test_block_user_revokes_login_and_token(db, admin, student):
    token = auth_service.login(db, "student@aogu.kz", "student123")["token"]
    assert auth_service.user_from_token(db, token) is not None
    adm.update_user(db, admin["id"], student["id"], is_active=False)
    assert auth_service.user_from_token(db, token) is None               # бұрынғы токен бірден жарамсыз
    with pytest.raises(AppError) as e:
        auth_service.login(db, "student@aogu.kz", "student123")
    assert e.value.status_code == 403 and "бұғатталған" in e.value.detail
    with pytest.raises(AppError) as e:                                   # қате құпиясөз - 401, бұғат жайлы ақпарат ашылмайды
        auth_service.login(db, "student@aogu.kz", "wrong")
    assert e.value.status_code == 401
    adm.update_user(db, admin["id"], student["id"], is_active=True)
    assert auth_service.login(db, "student@aogu.kz", "student123")["token"]


def test_admin_cannot_lock_self_or_last_admin(db, admin):
    for kw in ({"is_active": False}, {"role": "teacher"}):
        with pytest.raises(AppError) as e:
            adm.update_user(db, admin["id"], admin["id"], **kw)
        assert e.value.status_code == 400
    second = adm.create_user(db, admin["id"], "Екінші Әкімші", "a2@x.kz", "secret1", "admin")
    adm.update_user(db, admin["id"], second["id"], role="student")        # екіншісін түсіруге болады, біріншісі қалады
    with pytest.raises(AppError):                                         # соңғы әкімшіні басқа әкімші де түсіре алмайды
        other = adm.create_user(db, admin["id"], "Үшінші Әкімші", "a3@x.kz", "secret1", "admin")
        adm.update_user(db, other["id"], admin["id"], is_active=False)
        adm.update_user(db, admin["id"], other["id"], is_active=False)
        adm.update_user(db, other["id"], admin["id"], is_active=False)


def test_role_change_drops_assignments_and_password_reset(db, admin, teacher, student):
    adm.update_user(db, admin["id"], teacher["id"], role="student", full_name="  Жаңа Аты  ")
    assert db.execute("SELECT COUNT(*) FROM teacher_students WHERE teacher_id=?", (teacher["id"],)).fetchone()[0] == 0
    row = user_by_email(db, "teacher@aogu.kz")
    assert row["role"] == "student" and row["full_name"] == "Жаңа Аты"
    adm.update_user(db, admin["id"], student["id"], password="newpass1")
    assert auth_service.login(db, "student@aogu.kz", "newpass1")["token"]
    with pytest.raises(AppError):
        adm.update_user(db, admin["id"], student["id"], password="123")
    with pytest.raises(AppError) as e:
        adm.update_user(db, admin["id"], 9999, full_name="Name Ok")
    assert e.value.status_code == 404


def test_list_users_filters(db, admin, teacher2, student):
    assert {u["role"] for u in adm.list_users(db, "teacher")} == {"teacher"}
    assert [u["email"] for u in adm.list_users(db, q="ЕТБҚ-31")] == ["student@aogu.kz"]
    assert adm.list_users(db, "student")[0]["teacher_count"] == 1
    with pytest.raises(AppError):
        adm.list_users(db, "boss")


def test_assignments_set_get(db, admin, teacher, student, student2):
    adm.set_assignments(db, admin["id"], teacher["id"], [student2["id"]])
    v = adm.get_assignments(db, teacher["id"])
    assert {s["id"]: s["assigned"] for s in v["students"]} == {student["id"]: False, student2["id"]: True}
    for bad in ([teacher["id"]], [9999]):
        with pytest.raises(AppError) as e:
            adm.set_assignments(db, admin["id"], teacher["id"], bad)
        assert e.value.status_code == 400
    with pytest.raises(AppError):
        adm.get_assignments(db, student["id"])                            # оқытушы емес
    adm.set_assignments(db, admin["id"], teacher["id"], [])
    assert access.assigned_student_ids(db, teacher["id"]) == set()


# ======================================================================= статистика, журнал
def test_system_stats(db, evaluator, teacher, student, student2):
    upload(db, evaluator, student, validator=DocumentValidator())
    s = adm.system_stats(db)
    assert s["users"]["by_role"] == {"admin": 1, "student": 2, "teacher": 1} and s["users"]["total"] == 4
    assert s["portfolios"]["total"] == 1 and s["portfolios"]["by_status"] == {"pending": 1}
    assert s["validator"]["total_runs"] == 1 and s["validator"]["fallback_runs"] == 1
    assert s["assignments"]["unassigned_students"] == 1                   # student2 ешкімге тағайындалмаған
    assert json.dumps(s)


def test_read_logs_filters_and_limits(isolated_env):
    from app.config import get_settings
    d = get_settings().log_dir; d.mkdir(parents=True, exist_ok=True)
    (d / "app.log").write_text("\n".join(
        f"2026-12-03 10:00:{i:02d},000 {'ERROR' if i % 10 == 0 else 'INFO'} eportfolio.x: хабар {i}" for i in range(60)),
        encoding="utf-8")
    assert len(adm.read_logs(10)["lines"]) == 10 and adm.read_logs(10)["lines"][-1].endswith("хабар 59")
    err = adm.read_logs(100, "error")["lines"]
    assert len(err) == 6 and all(" ERROR " in l for l in err)
    assert adm.read_logs(100, "", "хабар 5")["lines"][0].endswith("хабар 5")
    assert len(adm.read_logs(99999)["lines"]) == 60                       # шек 1000
    with pytest.raises(AppError):
        adm.read_logs(10, "LOUD")


def test_read_logs_missing_file(isolated_env):
    assert adm.read_logs()["available"] is False


# ======================================================================= көшіру (v3 -> v4)
def test_migration_v3_to_v4_backfills(isolated_env):
    from app.database import SCHEMA_VERSION, connection, init_db
    init_db()
    with connection() as c:
        c.execute("INSERT INTO users(full_name,email,password_hash,role,group_name) VALUES ('Ж Т','extra@x.kz','x','teacher','')")
        c.execute("INSERT INTO portfolios(user_id,title,category,level,ai_score,status,teacher_score,teacher_comment) "
                  "VALUES (3,'Ескі','science','university',40,'confirmed',45,'жақсы')")
        c.execute("INSERT INTO portfolios(user_id,title,category,level,ai_score,status) VALUES (3,'Жаңа','science','university',40,'pending')")
        c.execute("DROP TABLE teacher_students"); c.execute("DROP TABLE portfolio_reviews")
        c.execute("PRAGMA user_version = 3"); c.commit()
    init_db()
    with connection() as c:
        assert c.execute("SELECT COUNT(*) FROM teacher_students").fetchone()[0] == 2      # 2 оқытушы x 1 студент
        h = c.execute("SELECT * FROM portfolio_reviews").fetchall()
        assert len(h) == 1 and h[0]["final_score"] == 45 and h[0]["action"] == "confirmed"
        assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    init_db()                                                             # қайталап іске қосу көшіруді екі еселемейді
    with connection() as c:
        assert c.execute("SELECT COUNT(*) FROM portfolio_reviews").fetchone()[0] == 1
