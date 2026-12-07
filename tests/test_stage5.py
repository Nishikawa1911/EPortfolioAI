# test_stage5.py - 5-этап: Teacher/Admin dashboard жетілдірулері
# (бекітілген ресми балл, атомарлы қайта есептеу, баптау тарихы, Validator параметрлері, оқытушы шолуы мен кезегі)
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

TXT3 = "Волонтерлік акцияға белсенді қатысып, алғыс хат алдым. ".encode() * 6
NEW_W = {"science": 0.5, "olympiad": 0.2, "project": 0.2, "social": 0.1}


@pytest.fixture
def student2(db):
    return adm.create_user(db, 1, "Екінші Студент", "s2@aogu.kz", "secret1", "student", "ЕТБҚ-32")


@pytest.fixture
def teacher2(db):
    return adm.create_user(db, 1, "Басқа Оқытушы", "t2@aogu.kz", "secret1", "teacher")


def portfolio(db, pid):
    return db.execute("SELECT * FROM portfolios WHERE id=?", (pid,)).fetchone()


# ======================================================================= Б нұсқасы: бекітілген ресми балл
def test_confirm_freezes_official_score_against_weight_change(db, evaluator, teacher, admin, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    ai_before = portfolio(db, pid)["ai_score"]
    ps.review_portfolio(db, pid, "confirm", None, "ok", teacher["id"])          # балл өзгертілмеді
    p = portfolio(db, pid)
    assert p["teacher_score"] is None and p["approved_score"] == ai_before     # оқытушы бағасы бос, ресми балл бекітілді
    rating_before = ps.summary_for(db, student["id"])["total_rating"]
    adm.apply_weights(db, evaluator, NEW_W, admin["id"])
    p = portfolio(db, pid)
    assert p["ai_score"] != ai_before                                          # AI балл қайта есептелді
    assert ps.effective_score(p) == ai_before == p["approved_score"]           # ресми балл өзгермеді
    assert ps.summary_for(db, student["id"])["total_rating"] == rating_before


def test_confirm_with_teacher_score_freezes_that_score(db, evaluator, teacher, admin, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    ps.review_portfolio(db, pid, "confirm", 66.6, "ok", teacher["id"])
    adm.apply_ai_params(db, evaluator, {"level_multipliers": {"university": 3, "regional": 3, "republican": 3,
                                                              "international": 3}, "bonus_step": 5, "bonus_max": 15},
                        admin["id"])
    p = portfolio(db, pid)
    assert p["teacher_score"] == 66.6 and p["approved_score"] == 66.6 and ps.effective_score(p) == 66.6
    item = ps.summary_for(db, student["id"])["items"][0]
    assert item["approved_score"] == 66.6 and item["score"] == 66.6


def test_pending_items_still_follow_weights(db, evaluator, admin, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    before = ps.effective_score(portfolio(db, pid))
    adm.apply_weights(db, evaluator, NEW_W, admin["id"])
    p = portfolio(db, pid)
    assert p["approved_score"] is None and ps.effective_score(p) == p["ai_score"] != before


def test_revise_reject_and_resubmit_clear_official_score(db, evaluator, teacher, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    ps.review_portfolio(db, pid, "confirm", 50, "", teacher["id"])
    ps.review_portfolio(db, pid, "reject", None, "жалған", teacher["id"])
    assert portfolio(db, pid)["approved_score"] is None and ps.effective_score(portfolio(db, pid)) == 0
    ps.review_portfolio(db, pid, "confirm", None, "", teacher["id"])
    ps.review_portfolio(db, pid, "revise", None, "Түзетіңіз", teacher["id"])
    assert portfolio(db, pid)["approved_score"] is None
    ps.resubmit_portfolio(db, evaluator, student["id"], pid, "n.txt", TXT2)
    p = portfolio(db, pid)
    assert p["status"] == "pending" and p["approved_score"] is None


def test_review_history_final_score_uses_official_score(db, evaluator, teacher, admin, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    ps.review_portfolio(db, pid, "confirm", None, "", teacher["id"])
    h = ps.review_history(db, student["id"])[0]
    assert h["final_score"] == portfolio(db, pid)["approved_score"]


def test_report_uses_official_score(db, evaluator, teacher, admin, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    ps.review_portfolio(db, pid, "confirm", 42, "", teacher["id"])
    adm.apply_weights(db, evaluator, NEW_W, admin["id"])
    assert ps.build_report(db, student["id"])["items"][0]["score"] == 42


# ======================================================================= көшу v4 -> v5
def test_migration_v4_to_v5_freezes_existing_confirmed(isolated_env):
    from app.database import SCHEMA_VERSION, connection, init_db
    assert SCHEMA_VERSION >= 5        # 6-этапта 6-ға көтерілді; v4->v5 көшуі әлі де тексеріледі
    init_db()
    with connection() as c:
        c.execute("INSERT INTO portfolios(user_id,title,category,level,ai_score,status,teacher_score) "
                  "VALUES (3,'Мақұлданған','science','university',40,'confirmed',NULL)")
        c.execute("INSERT INTO portfolios(user_id,title,category,level,ai_score,status,teacher_score) "
                  "VALUES (3,'Бағаланған','science','university',40,'confirmed',47)")
        c.execute("INSERT INTO portfolios(user_id,title,category,level,ai_score,status) VALUES (3,'Жаңа','science','university',30,'pending')")
        c.execute("ALTER TABLE portfolios DROP COLUMN approved_score")
        c.execute("DROP TABLE settings_history")
        c.execute("PRAGMA user_version = 4"); c.commit()
    init_db()
    with connection() as c:
        rows = {r["title"]: r["approved_score"] for r in c.execute("SELECT title, approved_score FROM portfolios")}
        assert rows == {"Мақұлданған": 40, "Бағаланған": 47, "Жаңа": None}
        assert c.execute("SELECT COUNT(*) FROM settings_history").fetchone()[0] == 0
        assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        c.execute("UPDATE portfolios SET approved_score=99 WHERE title='Мақұлданған'"); c.commit()
    init_db()                                                             # қайта іске қосу бекітілген мәнді қайта жазбайды
    with connection() as c:
        assert c.execute("SELECT approved_score FROM portfolios WHERE title='Мақұлданған'").fetchone()[0] == 99


# ======================================================================= атомарлы қайта есептеу, тарих
def test_weights_rollback_on_recompute_failure(db, evaluator, admin, student, monkeypatch):
    upload(db, evaluator, student)
    pid = pid_of(db)
    before_w, before_score = dict(evaluator.category_weights), portfolio(db, pid)["ai_score"]
    db_w = db.execute("SELECT value FROM settings WHERE key='weights'").fetchone()[0]

    def boom(*a, **kw):
        raise RuntimeError("диск толды")
    monkeypatch.setattr(adm, "recompute_scores", boom)
    with pytest.raises(RuntimeError):
        adm.apply_weights(db, evaluator, NEW_W, admin["id"])
    assert evaluator.category_weights == before_w                               # жадтағы салмақ қайтарылды
    assert db.execute("SELECT value FROM settings WHERE key='weights'").fetchone()[0] == db_w
    assert portfolio(db, pid)["ai_score"] == before_score
    assert db.execute("SELECT COUNT(*) FROM settings_history").fetchone()[0] == 0


def test_ai_params_rollback_on_failure(db, evaluator, admin, monkeypatch):
    before = adm._current_ai_params(evaluator)
    monkeypatch.setattr(adm, "recompute_scores", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("x")))
    new = {"level_multipliers": {"university": 2, "regional": 2, "republican": 2, "international": 2},
           "bonus_step": 9, "bonus_max": 30}
    with pytest.raises(RuntimeError):
        adm.apply_ai_params(db, evaluator, new, admin["id"])
    assert adm._current_ai_params(evaluator) == before
    assert db.execute("SELECT COUNT(*) FROM settings WHERE key='ai_params'").fetchone()[0] == 0


def test_all_zero_weights_rejected(db, evaluator, admin):
    with pytest.raises(AppError) as e:
        adm.apply_weights(db, evaluator, {"science": 0, "olympiad": 0, "project": 0, "social": 0}, admin["id"])
    assert e.value.status_code == 400


def test_recompute_keeps_earlier_evaluations(db, evaluator, teacher, admin, student):
    upload(db, evaluator, student)
    pid = pid_of(db)
    ps.review_portfolio(db, pid, "revise", None, "Ауыстырыңыз", teacher["id"])
    ps.resubmit_portfolio(db, evaluator, student["id"], pid, "n.txt", TXT2)
    first, second = [r["score"] for r in db.execute("SELECT score FROM ai_evaluations ORDER BY id")]
    adm.apply_weights(db, evaluator, NEW_W, admin["id"])
    new_first, new_second = [r["score"] for r in db.execute("SELECT score FROM ai_evaluations ORDER BY id")]
    assert new_first == first                                                    # тарих сақталды
    assert new_second == portfolio(db, pid)["ai_score"]                          # соңғысы жаңарды


def test_unchanged_weights_do_not_shift_scores(db, evaluator, admin, student):
    upload(db, evaluator, student)
    before = portfolio(db, pid_of(db))["ai_score"]
    adm.apply_weights(db, evaluator, dict(evaluator.category_weights), admin["id"])
    assert portfolio(db, pid_of(db))["ai_score"] == before


def test_gemini_score_matches_stored_rounded_values(monkeypatch):
    payload = json.dumps({"category": "science", "level": "republican", "completeness": 0.666,
                          "confidence": 0.9, "quality_factor": 1.234, "feedback": "ok"})
    _fake_genai(monkeypatch, lambda **kw: types.SimpleNamespace(text=payload))
    ev = PortfolioAIEvaluator()
    r = ev.classify_and_score("Мақала")
    assert r["completeness"] == 0.67 and r["quality_factor"] == 1.23
    assert r["ai_score"] == ev.compute_score(r["category"], r["level"], r["completeness"], r["quality_factor"])


def test_fallback_score_matches_stored_rounded_values():
    ev = PortfolioAIEvaluator()
    r = ev.classify_and_score("Конференция мақала " * 17)                        # 34 сөз -> 0.68
    assert r["ai_score"] == ev.compute_score(r["category"], r["level"], r["completeness"], r["quality_factor"])


def test_settings_history_records_changes(db, evaluator, admin, student):
    adm.apply_weights(db, evaluator, NEW_W, admin["id"])
    params = {"level_multipliers": {"university": 1.1, "regional": 1.2, "republican": 1.5, "international": 2.0},
              "bonus_step": 4, "bonus_max": 12}
    adm.apply_ai_params(db, evaluator, params, admin["id"])
    adm.apply_system_params(db, {"validator_max_runs": 3}, admin["id"])
    h = adm.settings_history(db)
    assert [x["key"] for x in h] == ["system_params", "ai_params", "weights"]     # жаңасы алдымен
    w = h[2]
    assert w["old"] == {"science": 0.35, "olympiad": 0.30, "project": 0.25, "social": 0.10}   # бұрынғы салмақ сақталды
    assert w["new"] == NEW_W and w["changed_by_name"] == admin["full_name"]
    assert h[1]["old"] is None and h[1]["new"]["bonus_step"] == 4
    assert [x["key"] for x in adm.settings_history(db, "weights")] == ["weights"]
    with pytest.raises(AppError):
        adm.settings_history(db, "secret")


# ======================================================================= Validator параметрлері
def test_system_params_validation(db, admin):
    for bad in ({}, {"validator_max_runs": 0}, {"validator_max_runs": 99}, {"validator_max_runs": "x"}):
        with pytest.raises(AppError) as e:
            adm.apply_system_params(db, bad, admin["id"])
        assert e.value.status_code == 400


def test_system_params_override_env_and_reset(db, admin, monkeypatch):
    from app.database import load_system_params
    monkeypatch.setenv("EPORTFOLIO_VALIDATOR_MAX_RUNS", "7")
    assert load_system_params(db)["validator_max_runs"] == 7
    out = adm.apply_system_params(db, {"validator_max_runs": 2}, admin["id"])
    assert out["validator_max_runs"] == 2 and out["source"]["validator_max_runs"] == "admin"
    assert out["source"]["validate_on_upload"] == "env"
    out = adm.apply_system_params(db, {"validate_on_upload": False}, admin["id"])
    assert out["validator_max_runs"] == 2 and out["validate_on_upload"] is False     # алдыңғы өзгеріс сақталды
    out = adm.reset_system_params(db, admin["id"])
    assert out["validator_max_runs"] == 7 and out["source"]["validator_max_runs"] == "env"


def test_system_params_change_validator_behaviour(db, evaluator, admin, student):
    adm.apply_system_params(db, {"validate_on_upload": False, "validator_max_runs": 1}, admin["id"])
    out = upload(db, evaluator, student, validator=DocumentValidator())
    assert out["validation"] is None                                             # жүктеуде тексеру өшірулі
    pid = pid_of(db)
    vs.student_rerun(db, DocumentValidator(), pid, student)
    with pytest.raises(AppError) as e:                                           # шек = 1
        vs.student_rerun(db, DocumentValidator(), pid, student)
    assert e.value.status_code == 429
    assert adm.ai_settings_view(evaluator)["validator_max_runs"] == 1


# ======================================================================= пошта, жүктеме
def test_admin_changes_email(db, admin, student, student2):
    u = adm.update_user(db, admin["id"], student["id"], email="  New.Mail@AOGU.kz ")
    assert u["email"] == "new.mail@aogu.kz"
    assert auth_service.login(db, "new.mail@aogu.kz", "student123")["user"]["id"] == student["id"]
    with pytest.raises(AppError) as e:
        adm.update_user(db, admin["id"], student["id"], email="s2@aogu.kz")
    assert e.value.status_code == 409
    with pytest.raises(AppError) as e:
        adm.update_user(db, admin["id"], student["id"], email="жарамсыз")
    assert e.value.status_code == 400
    assert adm.update_user(db, admin["id"], student["id"], email="new.mail@aogu.kz")["email"] == "new.mail@aogu.kz"


def test_stats_include_teacher_load(db, evaluator, teacher, teacher2, student, student2):
    adm.set_assignments(db, 1, teacher2["id"], [student2["id"]])
    upload(db, evaluator, student, validator=DocumentValidator())
    pr.save_doc_status(db, student, 3, "submitted", "", None)
    load = {t["id"]: t for t in adm.system_stats(db)["teacher_load"]}
    assert load[teacher["id"]]["students"] == 1 and load[teacher["id"]]["pending_items"] == 1
    assert load[teacher["id"]]["validation_pending"] == 1 and load[teacher["id"]]["practice_submitted"] == 1
    assert load[teacher2["id"]]["pending_items"] == 0 and load[teacher2["id"]]["practice_submitted"] == 0


# ======================================================================= оқытушы: шолу, кезек, белгілер
def test_overview_is_scoped(db, evaluator, admin, teacher, teacher2, student, student2):
    adm.set_assignments(db, 1, teacher2["id"], [student2["id"]])
    upload(db, evaluator, student, validator=DocumentValidator())
    upload(db, evaluator, student2, title="Олимпиада", name="b.txt", content=TXT2)
    pr.save_doc_status(db, student, 1, "submitted", "", None)
    pr.save_diary_entry(db, student, "2026-12-07", "Жұмыс жасадым", None, None, None)
    mine = ts.overview(db, teacher)
    assert mine["scope"] == "assigned" and mine["students"] == 1 and mine["pending_items"] == 1
    assert mine["validation_pending"] == 1 and mine["practice_submitted"] == 1 and mine["diary_unchecked"] == 1
    theirs = ts.overview(db, teacher2)
    assert theirs["students"] == 1 and theirs["pending_items"] == 1 and theirs["practice_submitted"] == 0
    everyone = ts.overview(db, admin)
    assert everyone["scope"] == "all" and everyone["students"] == 2 and everyone["pending_items"] == 2
    with pytest.raises(AppError) as e:
        ts.overview(db, student)
    assert e.value.status_code == 403


def test_queue_contents_scope_and_filters(db, evaluator, teacher, teacher2, student, student2):
    adm.set_assignments(db, 1, teacher2["id"], [student2["id"]])
    upload(db, evaluator, student, validator=DocumentValidator())
    pid = pid_of(db)
    upload(db, evaluator, student2, title="Бөтен", name="b.txt", content=TXT2)
    pr.save_doc_status(db, student, 5, "submitted", "", None)
    q = ts.queue(db, teacher)
    assert {x["type"] for x in q} == {"portfolio", "practice"}
    assert all(x["student_id"] == student["id"] for x in q)                      # бөтен студент көрінбейді
    item = next(x for x in q if x["type"] == "portfolio")
    assert item["portfolio_id"] == pid and item["needs_review"] and item["needs_validation_review"]
    assert [x["type"] for x in ts.queue(db, teacher, "practice")] == ["practice"]
    ps.review_portfolio(db, pid, "confirm", None, "", teacher["id"])            # тексерілді -> тек Validator шолуы қалды
    assert ts.queue(db, teacher, "portfolio") == []
    left = ts.queue(db, teacher, "validation")
    assert len(left) == 1 and not left[0]["needs_review"]
    vs.review_validation(db, pid, teacher["id"], "agreed", "", None)
    assert ts.queue(db, teacher, "validation") == []
    pr.save_doc_status(db, teacher, 5, "accepted", "", student["id"])
    assert ts.queue(db, teacher) == []
    with pytest.raises(AppError):
        ts.queue(db, teacher, "bad")


def test_rejected_items_leave_validation_queue(db, evaluator, teacher, student):
    upload(db, evaluator, student, validator=DocumentValidator())
    ps.review_portfolio(db, pid_of(db), "reject", None, "жалған", teacher["id"])
    assert ts.queue(db, teacher) == [] and ts.overview(db, teacher)["validation_pending"] == 0


def test_student_totals_report_waiting_counts(db, evaluator, teacher, student):
    upload(db, evaluator, student, validator=DocumentValidator())
    upload(db, evaluator, student, title="Екінші", name="b.txt", content=TXT3)
    ps.review_portfolio(db, pid_of(db), "revise", None, "Түзетіңіз", teacher["id"])
    t = next(x for x in ps.all_student_totals(db) if x["id"] == student["id"])
    assert t["pending"] == 1 and t["revision"] == 1 and t["validation_pending"] == 1 and t["count"] == 2


def test_student_totals_ratings_unchanged_by_refactor(db, evaluator, teacher, student, student2):
    upload(db, evaluator, student)
    upload(db, evaluator, student2, title="Олимпиада", name="b.txt", content=TXT2)
    upload(db, evaluator, student2, title="Волонтер", name="c.txt", content=TXT3)
    totals = ps.all_student_totals(db)
    for t in totals:                                                             # бір сұраныспен = бұрынғы есептеу
        assert t["rating"] == ps.total_rating(ps.student_items(db, t["id"]))
    assert [t["rank"] for t in totals] == [1, 2] and totals[0]["rating"] >= totals[1]["rating"]
