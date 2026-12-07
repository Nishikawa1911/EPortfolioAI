import pytest

from app import config
from app.errors import AppError
from app.services import admin_service, auth_service, portfolio_service as ps, practice_service as pr
from tests.test_extractor import make_docx

TXT = "Республикалық ғылыми конференцияда баяндама жасадым, мақала жарияланды. ".encode() * 5


def upload(db, evaluator, user, title="Мақала", name="a.txt", content=TXT, desc=""):
    return ps.create_portfolio_item(db, evaluator, user["id"], title, desc, name, content)


# ---------------- auth
def test_register_login_and_token_user(db):
    out = auth_service.register_student(db, "  Жаңа Студент ", "NEW@Mail.kz", "secret1", " ЕТБҚ-31 ")
    assert out["user"]["email"] == "new@mail.kz" and out["user"]["role"] == "student"
    assert out["user"]["group_name"] == "ЕТБҚ-31"
    assert "password_hash" not in out["user"]
    again = auth_service.login(db, "new@mail.kz", "secret1")
    assert auth_service.user_from_token(db, again["token"])["id"] == out["user"]["id"]


@pytest.mark.parametrize("name,email,pwd", [("ab", "a@b.kz", "123456"), ("Name Ok", "nomail", "123456"),
                                            ("Name Ok", "a@b.kz", "123")])
def test_register_validation(db, name, email, pwd):
    with pytest.raises(AppError) as e:
        auth_service.register_student(db, name, email, pwd)
    assert e.value.status_code == 400


def test_register_duplicate_email_409(db):
    with pytest.raises(AppError) as e:
        auth_service.register_student(db, "Duplicate", "student@aogu.kz", "secret1")
    assert e.value.status_code == 409


def test_login_failures_are_uniform_401(db):
    for email, pwd in (("student@aogu.kz", "bad"), ("nobody@x.kz", "bad")):
        with pytest.raises(AppError) as e:
            auth_service.login(db, email, pwd)
        assert e.value.status_code == 401 and e.value.detail == "Пошта немесе құпиясөз қате."


def test_user_from_bad_or_orphan_token(db):
    from app.security import create_token
    assert auth_service.user_from_token(db, "junk") is None
    assert auth_service.user_from_token(db, create_token(9999, "student")) is None


# ---------------- upload
def test_upload_success_stores_everything(db, evaluator, student):
    out = upload(db, evaluator, student)
    a = out["artifact_analysis"]
    assert out["status"] == "success" and a["category"] == "science" and a["category_name"]
    row = db.execute("SELECT * FROM portfolios").fetchone()
    assert row["quality_factor"] == 1.0 and row["status"] == "pending"
    ev = db.execute("SELECT * FROM ai_evaluations").fetchone()
    assert ev["engine"] == "tfidf-fallback" and ev["feedback"]
    art = db.execute("SELECT * FROM artifacts").fetchone()
    assert art["file_path"].startswith(str(config.get_settings().upload_dir))
    assert out["total_student_rating"] == ps.summary_for(db, student["id"])["total_rating"]


def test_upload_docx_works(db, evaluator, student):
    out = upload(db, evaluator, student, name="d.docx", content=make_docx("Халықаралық хакатон жүлдегері диплом"))
    assert out["artifact_analysis"]["category"] == "olympiad"


@pytest.mark.parametrize("kwargs,status", [
    (dict(content=b""), 400),
    (dict(content=b"x" * (10 * 1024 * 1024 + 1)), 413),
    (dict(name="virus.exe", content=b"MZ"), 415),
    (dict(name="fake.pdf", content=b"not a pdf"), 415),
    (dict(title="   "), 400),
])
def test_upload_rejections(db, evaluator, student, kwargs, status):
    with pytest.raises(AppError) as e:
        upload(db, evaluator, student, **kwargs)
    assert e.value.status_code == status
    assert db.execute("SELECT COUNT(*) FROM portfolios").fetchone()[0] == 0


def test_duplicate_file_rejected_and_no_orphan_file(db, evaluator, student):
    upload(db, evaluator, student)
    n_files = len(list(config.get_settings().upload_dir.iterdir()))
    with pytest.raises(AppError) as e:
        upload(db, evaluator, student, title="Басқа атау")
    assert e.value.status_code == 409
    assert len(list(config.get_settings().upload_dir.iterdir())) == n_files


def test_path_traversal_filename_is_neutralised(db, evaluator, student):
    upload(db, evaluator, student, name="../../evil.txt")
    saved = list(config.get_settings().upload_dir.iterdir())
    assert len(saved) == 1 and saved[0].parent == config.get_settings().upload_dir
    assert "/" not in saved[0].name


# ---------------- rating / review
def test_rating_rank_and_review_flow(db, evaluator, student, teacher):
    upload(db, evaluator, student)
    s = ps.summary_for(db, student["id"])
    assert s["artifact_count"] == 1 and s["rank"] == 1 and s["students_total"] == 1
    pid = s["items"][0]["id"]
    ai = s["items"][0]["ai_score"]

    ps.review_portfolio(db, pid, "confirm", 50.0, " ok ", teacher["id"])
    item = ps.summary_for(db, student["id"])["items"][0]
    assert item["status"] == "confirmed" and item["teacher_score"] == 50.0 and item["score"] == 50.0
    assert item["teacher_comment"] == "ok"

    ps.review_portfolio(db, pid, "confirm", ai, "same", teacher["id"])  # AI баллын өзгертпесе - teacher_score жоқ
    assert ps.summary_for(db, student["id"])["items"][0]["teacher_score"] is None

    ps.review_portfolio(db, pid, "reject", None, "жарамсыз", teacher["id"])
    s = ps.summary_for(db, student["id"])
    assert s["total_rating"] == 0.0 and s["items"][0]["score"] == 0.0
    assert ps.build_report(db, student["id"])["items"] == []  # қабылданбағандар есепте жоқ


@pytest.mark.parametrize("action,score,status", [("approve", None, 400), ("confirm", -1, 400), ("confirm", 1001, 400)])
def test_review_validation(db, evaluator, student, teacher, action, score, status):
    upload(db, evaluator, student)
    pid = db.execute("SELECT id FROM portfolios").fetchone()[0]
    with pytest.raises(AppError) as e:
        ps.review_portfolio(db, pid, action, score, "", teacher["id"])
    assert e.value.status_code == status


def test_review_missing_portfolio_404(db, teacher):
    with pytest.raises(AppError) as e:
        ps.review_portfolio(db, 999, "reject", None, "", teacher["id"])
    assert e.value.status_code == 404


def test_group_filter_and_get_student(db, student, teacher):
    totals = ps.all_student_totals(db)
    assert [t["email"] for t in ps.filter_students_by_group(totals, "етбқ")] == ["student@aogu.kz"]
    assert ps.filter_students_by_group(totals, "zzz") == []
    assert len(ps.filter_students_by_group(totals, "  ")) == 1
    with pytest.raises(AppError) as e:
        ps.get_student(db, teacher["id"])  # оқытушы студент емес
    assert e.value.status_code == 404


def test_recommendations_cover_missing_categories(db):
    assert len(ps.generate_ai_recommendations([])) == 4


# ---------------- admin weights
def test_weights_recompute_keeps_quality_factor(db, evaluator, student, admin):
    upload(db, evaluator, student)
    db.execute("UPDATE portfolios SET quality_factor=1.2")
    db.commit()
    admin_service.apply_weights(db, evaluator, {"science": 0.5, "olympiad": 0.2, "project": 0.2, "social": 0.1}, admin["id"])
    row = db.execute("SELECT * FROM portfolios").fetchone()
    expected = evaluator.compute_score(row["category"], row["level"], row["completeness"], 1.2)
    assert row["ai_score"] == expected
    assert db.execute("SELECT score FROM ai_evaluations").fetchone()[0] == expected
    assert evaluator.category_weights["science"] == 0.5


def test_weights_out_of_range_rejected_and_nothing_saved(db, evaluator, admin):
    before = dict(evaluator.category_weights)
    with pytest.raises(AppError) as e:
        admin_service.apply_weights(db, evaluator, {"science": 1.5, "olympiad": 0.2, "project": 0.2, "social": 0.1}, admin["id"])
    assert e.value.status_code == 400 and evaluator.category_weights == before


# ---------------- practice
def test_working_days_skips_weekends_and_bad_input():
    assert pr.working_days("2026-12-04", "2026-12-08") == ["2026-12-04", "2026-12-07", "2026-12-08"]
    assert pr.working_days("2026-12-08", "2026-12-04") == []
    assert pr.working_days("bad", "2026-12-04") == []
    assert pr.working_days("2020-01-01", "2026-01-01") == []


def test_practice_payload_defaults_then_saved(db, student):
    p = pr.practice_payload(db, student["id"])
    assert p["profile"]["city"] == "Ақтөбе" and p["working_days"] == [] and p["progress"] == {"filled": 0, "total": 0}
    out = pr.save_profile(db, student["id"], {"org_name": "ЖШС Тест", "start_date": "2026-12-07",
                                              "end_date": "2026-12-11", "evil; DROP TABLE users": "x"})
    assert out["profile"]["org_name"] == "ЖШС Тест" and len(out["working_days"]) == 5
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 3  # белгісіз өріс еленбеді
    pr.save_profile(db, student["id"], {"main_sections": "not json"})
    assert pr.practice_payload(db, student["id"])["main_sections"] == []


def test_diary_permissions(db, student, teacher):
    pr.save_profile(db, student["id"], {"start_date": "2026-12-07", "end_date": "2026-12-07"})
    pr.save_diary_entry(db, student, "2026-12-07", "жұмыс жасадым", True, "өзім белгіледім", None)
    d = pr.practice_payload(db, student["id"])["diary"]["2026-12-07"]
    assert d["text"] == "жұмыс жасадым" and d["checked"] is False and d["comment"] == ""  # студент белгі қоя алмайды
    pr.save_diary_entry(db, teacher, "2026-12-07", "мәтінді өзгертпек", True, "Дұрыс", student["id"])
    d = pr.practice_payload(db, student["id"])["diary"]["2026-12-07"]
    assert d["text"] == "жұмыс жасадым" and d["checked"] is True and d["comment"] == "Дұрыс"
    assert pr.practice_payload(db, student["id"])["progress"]["filled"] == 1


def test_diary_validation_and_target_errors(db, student, teacher, admin):
    with pytest.raises(AppError) as e:
        pr.save_diary_entry(db, student, "07.12.2026", "x", None, None, None)
    assert e.value.status_code == 400
    with pytest.raises(AppError) as e:
        pr.save_diary_entry(db, teacher, "2026-12-07", None, True, None, None)
    assert e.value.status_code == 400
    for bad_id in (9999, admin["id"]):  # жоқ id және студент емес id: 500 емес, 404
        with pytest.raises(AppError) as e:
            pr.save_diary_entry(db, teacher, "2026-12-07", None, True, None, bad_id)
        assert e.value.status_code == 404


def test_doc_status_rules(db, student, teacher):
    pr.save_doc_status(db, student, 3, "submitted", "ignored", None)
    assert pr.practice_payload(db, student["id"])["doc_statuses"]["3"] == {"status": "submitted", "comment": ""}
    with pytest.raises(AppError) as e:
        pr.save_doc_status(db, student, 3, "accepted", "", None)
    assert e.value.status_code == 403
    with pytest.raises(AppError) as e:
        pr.save_doc_status(db, student, 3, "weird", "", None)
    assert e.value.status_code == 400
    for n in (0, 13):
        with pytest.raises(AppError) as e:
            pr.save_doc_status(db, student, n, "draft", "", None)
        assert e.value.status_code == 400
    pr.save_doc_status(db, teacher, 3, "revise", "  Түзетіңіз ", student["id"])
    pr.save_doc_status(db, student, 3, "submitted", "", None)  # студент қайта жібергенде пікір сақталады
    assert pr.practice_payload(db, student["id"])["doc_statuses"]["3"] == {"status": "submitted", "comment": "Түзетіңіз"}


def test_teacher_view(db, student):
    v = pr.teacher_view(db, student["id"])
    assert v["student"]["email"] == "student@aogu.kz" and "profile" in v
    with pytest.raises(AppError):
        pr.teacher_view(db, 9999)
