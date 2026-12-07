# test_stage6.py - 6-этап: практика құжаттарының файлдары, бос өрістер, PDF, тапсырмалар, миграция (сервис деңгейі).
import json
import sqlite3

import pytest

from app.errors import AppError
from app.services import admin_service as adm
from app.services import practice_docs as pd
from app.services import practice_service as pr
from app.services import practice_tasks as pt
from app.services import teacher_service as ts
from tests.practice_fixtures import FULL_PROFILE, STUDENT_NAME, correct_docx, fill_student, make_docx


@pytest.fixture
def student2(db):
    return adm.create_user(db, 1, "Екінші Студент", "s2@aogu.kz", "secret1", "student", "ЕТБҚ-32")


@pytest.fixture
def teacher2(db):
    return adm.create_user(db, 1, "Басқа Оқытушы", "t2@aogu.kz", "secret1", "teacher")


@pytest.fixture
def filled(db, student):
    fill_student(db, student)
    return student


def raises(code, fn, *a, **kw):
    with pytest.raises(AppError) as e:
        fn(*a, **kw)
    assert e.value.status_code == code, e.value.detail
    return e.value.detail


# ======================================================================= миграция v5 -> v6
def test_migration_v5_to_v6_keeps_data(isolated_env):
    from app.database import connection, init_db
    init_db()
    with connection() as c:
        sid = c.execute("SELECT id FROM users WHERE role='student'").fetchone()[0]
        pr.save_profile(c, sid, {"org_name": "ЖШС Ескі", "faculty": "Ескі факультет"})
        # 5-этап күйіне қайтарамыз: жаңа кестелер мен баған жоқ
        c.execute("DROP TABLE practice_doc_files")
        c.execute("DROP TABLE practice_tasks")
        c.execute("ALTER TABLE practice_profiles DROP COLUMN dean")
        c.execute("PRAGMA user_version = 5")
        c.commit()
    init_db()
    with connection() as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 6
        cols = {r[1] for r in c.execute("PRAGMA table_info(practice_profiles)")}
        assert "dean" in cols
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"practice_doc_files", "practice_tasks"} <= tables
        row = c.execute("SELECT org_name, faculty, dean FROM practice_profiles WHERE user_id=?", (sid,)).fetchone()
        assert tuple(row) == ("ЖШС Ескі", "Ескі факультет", "")


def test_dean_is_saved_and_returned(db, student):
    out = pr.save_profile(db, student["id"], {"dean": "Адманова Г.Б"})
    assert out["profile"]["dean"] == "Адманова Г.Б"


# ======================================================================= бос өрістер (сервер ережесі)
def test_missing_fields_full_profile_is_empty(db, filled):
    miss = pd.missing_fields(pd.build_ctx(db, filled["id"]))
    assert miss == {n: [] for n in range(1, 13)}


def test_missing_fields_empty_profile(db, student):
    miss = pd.missing_fields(pd.build_ctx(db, student["id"]))
    assert all(miss[n] for n in range(1, 12)) and miss[12] == []
    assert "Факультет деканы" in miss[2]
    assert "Практика күндері" in miss[4] and "Мекемеден бекітілген жетекші" in miss[4]


def test_missing_fields_reports_empty_diary_days(db, student):
    fill_student(db, student, diary={"2026-01-12": "жұмыс"})
    assert "Күнделік жазбалары: 4 күн бос" in pd.missing_fields(pd.build_ctx(db, student["id"]))[4]


def test_payload_has_stage6_extras(db, filled):
    p = pr.practice_payload(db, filled["id"])
    assert p["doc_files"] == {} and p["tasks"] == [] and p["missing_fields"]["2"] == []
    assert set(pr.practice_payload(db, filled["id"], with_extras=False)) == {
        "profile", "main_sections", "working_days", "diary", "doc_statuses", "progress"}


# ======================================================================= DOCX тексеру
def test_docx_text_reads_kazakh_and_rejects_garbage():
    txt = pd.docx_text(make_docx(["Әліпби: ә і ң ғ ү ұ қ ө һ", "Екінші абзац"]))
    assert "ә і ң ғ ү ұ қ ө һ" in txt and txt.count("\n") == 1
    raises(400, pd.docx_text, b"not a zip")
    raises(413, pd.docx_text, b"0" * (pd.MAX_DOCX_BYTES + 1))
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "x")
    raises(400, pd.docx_text, buf.getvalue())


def test_check_document_detects_mismatch_and_wrong_template(db, filled):
    ctx = pd.build_ctx(db, filled["id"])
    ok = pd.check_document(1, ctx, pd.docx_text(correct_docx(db, filled["id"], 1)))
    assert ok == {"missing": [], "mismatched": [], "wrong_template": False}
    bad = pd.check_document(1, ctx, "Портфолио\nБасқа Студент")
    assert STUDENT_NAME in bad["mismatched"]
    assert pd.check_document(10, ctx, "Портфолио")["wrong_template"] is True


# ======================================================================= сақтау / жіберу ережелері
def test_submit_stores_version_and_sets_status(db, filled):
    meta = pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7), submit=True)
    assert meta["version"] == 1 and meta["submitted"] is True and meta["status"] == "submitted"
    path, name = pd.get_docx(db, filled, 7)
    assert path.is_file() and path.read_bytes().startswith(b"PK")
    assert name == "07_Кіріспе_Жақсылықова_Рабиға_v1.docx"
    assert pr.practice_payload(db, filled["id"])["doc_statuses"]["7"]["status"] == "submitted"


def test_same_file_is_not_duplicated_and_new_file_is_new_version(db, filled):
    content = correct_docx(db, filled["id"], 7)
    assert pd.save_file(db, filled, 7, content)["version"] == 1
    again = pd.save_file(db, filled, 7, content, submit=True)
    assert again["version"] == 1 and again["submitted"] is True
    assert pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7, extra=["қосымша"]))["version"] == 2
    assert [v["version"] for v in pd.versions(db, filled, 7, None)] == [2, 1]


def test_submit_with_missing_fields_is_rejected_but_draft_is_allowed(db, student):
    content = make_docx(["КІРІСПЕ"])
    detail = raises(422, pd.save_file, db, student, 7, content, True)
    assert "Кіріспе мәтіні" in detail
    meta = pd.save_file(db, student, 7, content, False)
    assert meta["missing_fields"] == ["Кіріспе мәтіні"] and meta["status"] == "draft"
    assert db.execute("SELECT COUNT(*) FROM practice_doc_status").fetchone()[0] == 0


def test_submit_with_stale_data_is_rejected(db, filled):
    old = correct_docx(db, filled["id"], 1)
    pr.save_profile(db, filled["id"], dict(FULL_PROFILE, grp="ИНФ-32"))   # студент деректі өзгертті
    detail = raises(422, pd.save_file, db, filled, 1, old, True)
    assert "ИНФ-32" in detail


def test_wrong_document_and_bad_number(db, filled):
    raises(400, pd.save_file, db, filled, 10, correct_docx(db, filled["id"], 1), True)
    raises(400, pd.save_file, db, filled, 13, correct_docx(db, filled["id"], 1), False)
    raises(400, pd.save_file, db, filled, 1, b"PK\x03\x04garbage", False)


def test_only_student_uploads(db, filled, teacher):
    raises(403, pd.save_file, db, teacher, 7, correct_docx(db, filled["id"], 7), False)


def test_accepted_document_is_locked(db, filled, teacher):
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7), submit=True)
    pr.save_doc_status(db, teacher, 7, "accepted", "Жақсы", filled["id"])
    raises(409, pd.save_file, db, filled, 7, correct_docx(db, filled["id"], 7, extra=["x"]), False)
    assert len(pd.versions(db, filled, 7, None)) == 1


def test_revise_then_resubmit_keeps_teacher_comment(db, filled, teacher):
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7), submit=True)
    pr.save_doc_status(db, teacher, 7, "revise", "Кіріспені толықтырыңыз", filled["id"])
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7, extra=["толықтырылды"]), submit=True)
    st = pr.practice_payload(db, filled["id"])["doc_statuses"]["7"]
    assert st == {"status": "submitted", "comment": "Кіріспені толықтырыңыз"}


def test_teacher_sees_submitted_version_not_later_draft(db, filled, teacher):
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7), submit=True)
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7, extra=["жоба"]), submit=False)
    t_path, t_name = pd.get_docx(db, teacher, 7, filled["id"])
    s_path, _ = pd.get_docx(db, filled, 7)
    assert t_name.endswith("_v1.docx") and s_path.name == "07_v2.docx"
    summary = pr.practice_payload(db, filled["id"])["doc_files"]["7"]
    assert summary["latest"]["version"] == 2 and summary["submitted"]["version"] == 1 and summary["versions"] == 2


def test_file_access_scope(db, filled, teacher, teacher2, student2, admin):
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7), submit=True)
    raises(403, pd.get_docx, db, teacher2, 7, filled["id"])          # тағайындалмаған оқытушы
    assert pd.get_docx(db, admin, 7, filled["id"])[0].is_file()      # әкімші - барлығы
    raises(404, pd.get_docx, db, student2, 7, filled["id"])          # студент тек өзінікін (оның файлы жоқ)
    raises(400, pd.get_docx, db, teacher, 7, None)
    raises(404, pd.get_docx, db, teacher, 7, 9999)
    raises(404, pd.get_docx, db, teacher, 7, filled["id"], 5)        # жоқ нұсқа


def test_pdf_without_libreoffice_gives_clear_503(db, filled, monkeypatch):
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7), submit=True)
    monkeypatch.setenv("EPORTFOLIO_SOFFICE", "/nonexistent/soffice")
    assert "LibreOffice" in raises(503, pd.get_pdf, db, filled, 7)


@pytest.mark.skipif(pd.find_soffice() is None, reason="LibreOffice орнатылмаған")
def test_pdf_export_keeps_kazakh_letters(db, filled):
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7), submit=True)
    path, name = pd.get_pdf(db, filled, 7)
    assert name.endswith(".pdf") and path.read_bytes().startswith(b"%PDF")
    pypdf = pytest.importorskip("pypdf")
    text = "".join(p.extract_text() for p in pypdf.PdfReader(str(path)).pages)
    assert "кәсіби білімді шыңдау" in text
    assert pd.get_pdf(db, filled, 7)[0] == path   # екінші рет кэштен


def test_storage_path_cannot_escape(db, filled):
    pd.save_file(db, filled, 7, correct_docx(db, filled["id"], 7))
    db.execute("UPDATE practice_doc_files SET file_path='../../eportfolio.db'")
    db.commit()
    raises(404, pd.get_docx, db, filled, 7)


def test_db_error_removes_written_file(db, filled):
    content = correct_docx(db, filled["id"], 7)
    db.execute("CREATE TRIGGER fail_ins BEFORE INSERT ON practice_doc_files BEGIN SELECT RAISE(ABORT, 'x'); END")
    db.commit()
    with pytest.raises(sqlite3.Error):
        pd.save_file(db, filled, 7, content)
    assert not list(pd._store_root().rglob("*.docx"))     # жартылай сақталған файл қалмайды


# ======================================================================= тапсырмалар
def test_teacher_assigns_task_and_student_completes(db, student, teacher):
    t = pt.create_task(db, teacher, "Желі схемасын сызу", "Visio немесе draw.io", "2026-01-20", student["id"])
    assert t["status"] == "todo" and t["user_id"] == student["id"]
    raises(403, pt.update_task, db, student, t["id"], {"title": "Өзгерттім"})        # оқытушы берген тапсырма
    raises(403, pt.update_task, db, student, t["id"], {"status": "accepted"})
    raises(403, pt.update_task, db, student, t["id"], {"teacher_comment": "өзім"})
    raises(403, pt.delete_task, db, student, t["id"])
    done = pt.update_task(db, student, t["id"], {"status": "done", "student_report": "Схема дайын, қосымшада."})
    assert done["status"] == "done" and done["student_report"].startswith("Схема")
    assert ts.overview(db, teacher)["practice_tasks_done"] == 1
    q = ts.queue(db, teacher, "task")
    assert len(q) == 1 and q[0]["task_id"] == t["id"] and q[0]["student_id"] == student["id"]
    raises(403, pt.update_task, db, teacher, t["id"], {"student_report": "x"})
    acc = pt.update_task(db, teacher, t["id"], {"status": "accepted", "teacher_comment": "Жарайсың"})
    assert acc["status"] == "accepted" and acc["teacher_comment"] == "Жарайсың"
    raises(409, pt.update_task, db, student, t["id"], {"student_report": "өзгерту"})
    assert ts.queue(db, teacher, "task") == []


def test_student_own_task_crud(db, student):
    t = pt.create_task(db, student, "  Есеп жазу  ", due_date="")
    assert t["title"] == "Есеп жазу" and t["created_by"] == student["id"]
    assert pt.update_task(db, student, t["id"], {"title": "Есептің 1-бөлімі"})["title"] == "Есептің 1-бөлімі"
    raises(400, pt.update_task, db, student, t["id"], {"status": "weird"})
    pt.delete_task(db, student, t["id"])
    assert pt.list_tasks(db, student) == []


def test_task_validation(db, student, teacher):
    raises(400, pt.create_task, db, student, "   ")
    raises(400, pt.create_task, db, student, "x", due_date="20.01.2026")
    raises(400, pt.create_task, db, student, "x", due_date="2026-02-30")
    raises(400, pt.create_task, db, student, "x" * 201)
    raises(400, pt.create_task, db, teacher, "x")                        # студент көрсетілмеген
    raises(404, pt.create_task, db, teacher, "x", student_id=9999)


def test_task_scope(db, student, teacher, teacher2, student2, admin):
    t = pt.create_task(db, teacher, "Тапсырма", student_id=student["id"])
    raises(403, pt.create_task, db, teacher2, "x", student_id=student["id"])
    raises(403, pt.list_tasks, db, teacher2, student["id"])
    raises(403, pt.update_task, db, teacher2, t["id"], {"status": "accepted"})
    raises(404, pt.update_task, db, student2, t["id"], {"status": "done"})   # бөтен тапсырма "жоқ"
    assert [x["id"] for x in pt.list_tasks(db, admin, student["id"])] == [t["id"]]
    assert pt.list_tasks(db, student2) == []
    pt.delete_task(db, teacher, t["id"])
    raises(404, pt.delete_task, db, teacher, t["id"])


def test_payload_includes_tasks_for_teacher_view(db, student, teacher):
    pt.create_task(db, teacher, "Тапсырма", student_id=student["id"])
    v = pr.teacher_view(db, student["id"], teacher)
    assert [x["title"] for x in v["tasks"]] == ["Тапсырма"] and v["tasks"][0]["created_by_name"] == "Байганова А.М."


def test_doc_names_match_frontend():
    import re
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "static" / "index.html").read_text(encoding="utf-8")
    block = html[html.index("const DOCS = {"):html.index("const SECTION_RANGES")]
    js = {int(n): (a, b) for n, a, b in re.findall(r"(\d+):\['([^']+)','([^']+)'\]", block)}
    assert js == pd.DOCS


def test_old_status_endpoint_still_works(db, student):
    # 1-5 этаптардағы жол (файлсыз мәртебе) бұзылмаған
    pr.save_doc_status(db, student, 3, "submitted", "", None)
    assert pr.practice_payload(db, student["id"])["doc_statuses"]["3"]["status"] == "submitted"
    assert json.loads(json.dumps(pr.practice_payload(db, student["id"])["doc_files"])) == {}


def test_regenerated_identical_content_is_not_a_new_version(db, filled):
    import io
    import time
    import zipfile
    first = correct_docx(db, filled["id"], 7)
    time.sleep(2.1)                       # zip уақыт белгісі басқа, мазмұны бірдей
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(first)) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            dst.writestr(zipfile.ZipInfo(info.filename, date_time=time.localtime()[:6]), src.read(info.filename))
    second = buf.getvalue()
    assert first != second
    assert pd.save_file(db, filled, 7, first)["version"] == 1
    assert pd.save_file(db, filled, 7, second)["version"] == 1
