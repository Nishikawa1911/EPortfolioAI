# practice_fixtures.py - 6-этап тесттеріне ортақ деректер: толық толтырылған практика профилі және қарапайым DOCX жасаушы.
import io
import json
import zipfile
from xml.sax.saxutils import escape

STUDENT_NAME = "Жақсылықова Рабиға"   # демо-студент (database.DEMO_USERS)
KAZAKH_LETTERS = "әіңғүұқөһӘІҢҒҮҰҚӨҺ"

FULL_PROFILE = {
    "specialty": "6B01501 – Информатика", "faculty": "Физика-математика",
    "dean": "Адманова Г.Б", "department": "Информатика және ақпараттық технологиялар",
    "course": "3", "grp": "ИНФ-31", "semester": "6", "uni_supervisor": "Байганова Ә.М.",
    "org_name": "Ақтөбе орман және жануарлар дүниесін қорғау", "org_kind": "КММ",
    "org_kind_full": "коммуналдық мемлекеттік мекемесі", "org_head": "Мурзагалиев Б.Б",
    "org_supervisor": "Боханов Ш.Т", "city": "Ақтөбе", "start_date": "2026-01-12", "end_date": "2026-01-16",
    "intro_text": "Өндірістік практиканың мақсаты – кәсіби білімді шыңдау.\nҚұжат өңдеу дағдыларын қалыптастыру.",
    "sec_history": "Мекеме 1995 жылы құрылған. Ұйымның тарихы үзіліссіз.",
    "sec_directions": "Негізгі бағыттар: орманды күзету, өрт қауіпсіздігі.",
    "sec_structure": "Құрылымы: басшылық, бөлімдер, ұжым.",
    "sec_staff": "Штатта 45 қызметкер бар: өрт сөндірушілер, ғалымдар.",
    "main_sections": json.dumps([
        {"level": 1, "title": "Жүйені талдау", "body": "Мекеменің ақпараттық жүйесі қарастырылды."},
        {"level": 2, "title": "Деректер қоры", "body": "SQLite кестелері құрылды, сұраныстар жазылды."},
    ], ensure_ascii=False),
    "diary_part1": "Компьютерлер, принтерлер, желілік жабдықтар.",
    "diary_part2": "Мадақтама: белсенділік үшін алғыс хат.",
    "diary_part3": "Практикант тапсырмаларды толық әрі уақытында орындады.",
    "characteristic_text": "Жақсылықова Рабиға практика барысында өзін жауапты, ұқыпты студент ретінде көрсетті.\n"
                           "Тапсырмаларды уақытында орындады.",
    "inst_id": 2,
}
WORK_DAYS = ["2026-01-12", "2026-01-13", "2026-01-14", "2026-01-15", "2026-01-16"]
DIARY = {d: f"{i + 1}-күн: құжаттармен жұмыс (ә, і, ң, ғ, ү, ұ, қ, ө, һ)" for i, d in enumerate(WORK_DAYS)}


def fill_student(conn, student, profile=None, diary=None):
    """Профиль мен күнделікті сервис арқылы сақтайды (API-дің өзі қолданатын жол)."""
    from app.services import practice_service as pr
    pr.save_profile(conn, student["id"], dict(profile if profile is not None else FULL_PROFILE))
    for day, text in (diary if diary is not None else DIARY).items():
        pr.save_diary_entry(conn, student, day, text, None, None, None)


def make_docx(paragraphs) -> bytes:
    """Ең қарапайым жарамды DOCX (тек сервер тексерісін сынауға; нақты құжаттар браузерде жасалады)."""
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>' for p in paragraphs)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'<w:body>{body}</w:body></w:document>')
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


def correct_docx(conn, student_id: int, doc_no: int, extra=()) -> bytes:
    """Сақталған профильге сай келетін құжат: шаблонның тұрақты мәтіні + студент деректері."""
    from app.services import practice_docs as pd
    ctx = pd.build_ctx(conn, student_id)
    lines = ([pd.ANCHORS[doc_no]] if pd.ANCHORS[doc_no] else []) + pd.expected_values(doc_no, ctx) + list(extra)
    return make_docx(lines or ["бос"])
