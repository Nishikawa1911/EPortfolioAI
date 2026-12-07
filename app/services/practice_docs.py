# practice_docs.py - 6-этап: өндірістік практиканың 12 құжатын серверде сақтау, тексеру, PDF-ке түрлендіру.
#
# 12 құжаттың генераторлары бұрынғыдай браузерде (static/index.html, GEN[1..12]) жұмыс істейді - олар өзгертілмеді.
# Сервер: (1) студент деректерінен әр құжатқа қажетті өрістердің толтырылуын тексереді (JS missingFields-пен бірдей),
# (2) браузерде жасалған DOCX-ті қабылдап, оның ішінде студент деректері шынымен тұрғанын тексереді,
# (3) әр нұсқаны жоймай сақтайды, (4) оқытушыға DOCX / PDF түрінде ашып беру үшін қолжетімді етеді.
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from ..config import get_settings
from ..constants import STAFF_ROLES
from ..errors import AppError
from . import access

logger = logging.getLogger("eportfolio.practice_docs")

# Атаулар static/index.html ішіндегі DOCS-пен бірдей (тест салыстырады). Өзгертпеңіз.
DOCS: Dict[int, Tuple[str, str]] = {
    1: ("Титулдық бет (Портфолио)", "01_Титулдық_бет_Портфолио"), 2: ("Нұсқау", "02_Нұсқау"),
    3: ("Күнделік титулы", "03_Күнделік_титулы"), 4: ("Күнделік-есеп", "04_Күнделік-есеп"),
    5: ("Есептің титулдық беті", "05_Есептің_титулдық_беті"), 6: ("Жоспар", "06_Жоспар"),
    7: ("Кіріспе", "07_Кіріспе"), 8: ("Ұйыммен танысу", "08_Ұйыммен_танысу"),
    9: ("Негізгі бөлім", "09_Негізгі_бөлім"), 10: ("Мінездеме", "10_Мінездеме"),
    11: ("Пікір", "11_Пікір"), 12: ("Сауалнама", "12_Сауалнама"),
}
# Құжат дұрыс шаблоннан жасалғанын көрсететін тұрақты мәтін (шаблонның өз мәтіні; 9-құжатта тұрақты мәтін жоқ)
ANCHORS: Dict[int, Optional[str]] = {
    1: "Портфолио", 2: "СТУДЕНТТЕРГЕ АРНАЛҒАН НҰСҚАУ", 3: "КҮНДЕЛІК", 4: "күнделік-есеп", 5: "ЕСЕБІ",
    6: "Жоспар", 7: "КІРІСПЕ", 8: "Ұйыммен танысу", 9: None, 10: "МІНЕЗДЕМЕ", 11: "Пікір", 12: "Сауалнама",
}
SECTION_KEYS = ("sec_history", "sec_directions", "sec_structure", "sec_staff")
SECTION_LABELS = {"sec_history": "1.1 тарихы", "sec_directions": "1.2 бағыттары",
                  "sec_structure": "1.3 құрылымы", "sec_staff": "1.4 штаттық құрам"}

MAX_DOCX_BYTES = 10 * 1024 * 1024          # браузер жасайтын құжаттар ~12-20 КБ
MAX_UNZIPPED_BYTES = 60 * 1024 * 1024       # zip-бомбадан қорғаныс
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_PDF_LOCK = threading.Lock()


def doc_title(n: int) -> str:
    return DOCS[n][0]


def doc_file_name(n: int) -> str:
    return DOCS[n][1]


def check_doc_no(doc_no: int) -> None:
    if doc_no not in DOCS:
        raise AppError(400, "Құжат нөмірі 1 мен 12 аралығында болуы керек.")


# ------------------------------------------------------------------ студент деректері (JS prBuildDocCtx-пен бірдей)
def _norm_faculty(s: str) -> str:
    s = (s or "").strip()
    return "" if not s else (s if s.lower().endswith("факультеті") else s + " факультеті")


def _norm_dept(s: str) -> str:
    s = (s or "").strip()
    return "" if not s else (s if s.lower().endswith("кафедрасы") else s + " кафедрасы")


def _lines(text: str) -> List[str]:
    return [x.strip() for x in (text or "").replace("\r", "").split("\n") if x.strip()]


def build_ctx(conn, student_id: int) -> dict:
    """Құжаттарға түсетін деректер дерекқордан (студент сақтаған күйінде) алынады."""
    from .practice_service import practice_payload
    payload = practice_payload(conn, student_id, with_extras=False)
    user = conn.execute("SELECT full_name FROM users WHERE id=?", (student_id,)).fetchone()
    p = payload["profile"]
    main = [m for m in payload["main_sections"] if isinstance(m, dict)]
    entries = {d: (payload["diary"].get(d, {}).get("text") or "") for d in payload["working_days"]}
    return {
        "name": (user["full_name"] if user else "").strip(),
        "specialty": (p.get("specialty") or "").strip(), "faculty": _norm_faculty(p.get("faculty")),
        "department": _norm_dept(p.get("department")), "uniSupervisor": (p.get("uni_supervisor") or "").strip(),
        "course": str(p.get("course") or "").strip(), "group": (p.get("grp") or "").strip(),
        "semester": str(p.get("semester") or "").strip(), "dean": (p.get("dean") or "").strip(),
        "city": (p.get("city") or "Ақтөбе").strip(), "orgName": (p.get("org_name") or "").strip(),
        "orgHead": (p.get("org_head") or "").strip(), "orgSupervisor": (p.get("org_supervisor") or "").strip(),
        "days": payload["working_days"], "entries": entries, "main": main,
        "intro": p.get("intro_text") or "", "characteristic": p.get("characteristic_text") or "",
        "sections": {k: (p.get(k) or "") for k in SECTION_KEYS},
    }


def missing_fields(c: dict) -> Dict[int, List[str]]:
    """Әр құжатта бос қалатын өрістер. static/index.html ішіндегі missingFields() функциясымен бірдей ереже
    (тест екеуін бір деректермен салыстырады)."""
    prof = [label for key, label in (("specialty", "Мамандық"), ("faculty", "Факультет"), ("department", "Кафедра"),
                                     ("uniSupervisor", "Университеттегі практика жетекшісі"), ("course", "Курс"),
                                     ("group", "Топ")) if not c[key]]
    org = ([] if c["orgName"] else ["Мекеме"]) + ([] if c["orgSupervisor"] else ["Мекемеден бекітілген жетекші"])
    sem = [] if c["semester"] else ["Семестр"]
    pick = lambda labels: [x for x in labels if x in prof]  # noqa: E731
    empty_days = sum(1 for d in c["days"] if not (c["entries"].get(d) or "").strip())
    L: Dict[int, List[str]] = {}
    L[1] = list(prof)
    L[2] = ([] if c["faculty"] else ["Факультет"]) + ([] if c["dean"] else ["Факультет деканы"]) + org
    L[3] = pick(["Факультет", "Кафедра", "Мамандық", "Курс", "Топ"]) + sem
    L[4] = (([] if c["days"] else ["Практика күндері"]) + org
            + ([] if c["uniSupervisor"] else ["Университеттегі жетекші"])
            + ([f"Күнделік жазбалары: {empty_days} күн бос"] if empty_days else []))
    L[5] = pick(["Факультет", "Кафедра", "Мамандық", "Курс"]) + sem
    L[6] = [] if c["main"] else ["Негізгі бөлім тақырыптары (қосымша)"]
    L[7] = [] if c["intro"].strip() else ["Кіріспе мәтіні"]
    L[8] = ["Мекеме"] if not c["orgName"] else [SECTION_LABELS[k] for k in SECTION_KEYS if not c["sections"][k].strip()]
    L[9] = [] if any((m.get("body") or "").strip() for m in c["main"]) else ["Негізгі бөлім мәтіні"]
    L[10] = [] if c["orgSupervisor"] else ["Мекеме жетекшісі"]
    L[11] = ([] if c["orgName"] else ["Мекеме"]) + ([] if c["orgHead"] else ["Мекеме басшысы"])
    L[12] = []
    return L


def expected_values(n: int, c: dict) -> List[str]:
    """Дайын құжаттың мәтінінде міндетті түрде кездесуі тиіс студент деректері (бос мәндер ескерілмейді)."""
    main_titles = [(m.get("title") or "").strip() for m in c["main"]]
    main_bodies = [line for m in c["main"] for line in _lines(m.get("body") or "")]
    vals = {
        1: [c["faculty"], c["department"], c["specialty"], c["uniSupervisor"], c["name"], c["group"], c["city"]],
        2: [c["orgName"], c["orgSupervisor"], c["dean"]],
        3: [c["faculty"], c["department"], c["specialty"], c["name"]],
        4: [c["name"], c["uniSupervisor"], c["orgName"], c["orgSupervisor"]] + [c["entries"][d] for d in c["days"]],
        5: [c["faculty"], c["department"], c["specialty"], c["name"]],
        6: main_titles,
        7: _lines(c["intro"]),
        8: [line for k in SECTION_KEYS for line in _lines(c["sections"][k])],
        9: main_titles + main_bodies,
        10: [c["name"], c["orgSupervisor"]] + _lines(c["characteristic"]),
        11: [c["orgName"], c["orgHead"]],
        12: [],
    }[n]
    return [v for v in vals if (v or "").strip()]


# ------------------------------------------------------------------ DOCX тексеру
def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().casefold()


def docx_text(content: bytes) -> str:
    """DOCX-тің word/document.xml мәтіні (абзацтар жаңа жолмен). Жарамсыз файл -> AppError(400)."""
    if len(content) > MAX_DOCX_BYTES:
        raise AppError(413, "Файл тым үлкен (ең көбі 10 МБ).")
    try:
        with zipfile.ZipFile(BytesIO(content)) as z:
            names = set(z.namelist())
            if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                raise AppError(400, "Бұл Word (.docx) құжаты емес.")
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED_BYTES:
                raise AppError(400, "Құжат құрылымы жарамсыз (тым үлкен).")
            xml = z.read("word/document.xml")
    except zipfile.BadZipFile:
        raise AppError(400, "Бұл Word (.docx) құжаты емес.")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise AppError(400, "Құжат ішіндегі XML бүлінген.")
    paras = []
    for p in root.iter(W_NS + "p"):
        buf = []
        for el in p.iter():
            if el.tag == W_NS + "t":
                buf.append(el.text or "")
            elif el.tag in (W_NS + "tab", W_NS + "br", W_NS + "cr"):
                buf.append(" ")
        paras.append("".join(buf))
    return "\n".join(paras)


def content_digest(content: bytes) -> str:
    """Құжат мазмұнының хэші: zip ішіндегі файлдар атауы мен мазмұны бойынша (zip уақыт белгілері ескерілмейді),
    сондықтан бірдей деректерден қайта жасалған құжат жаңа нұсқа ашпайды."""
    h = hashlib.sha256()
    with zipfile.ZipFile(BytesIO(content)) as z:
        for name in sorted(z.namelist()):
            h.update(name.encode("utf-8") + b"\0" + z.read(name) + b"\0")
    return h.hexdigest()


def check_document(n: int, c: dict, text: str) -> dict:
    """missing - профильде толтырылмаған өрістер; mismatched - профильде бар, бірақ құжатта жоқ мәндер
    (мысалы, студент деректерді сақтамай құжат жасаған); wrong_template - құжат басқа шаблоннан."""
    body = _squash(text)
    anchor = ANCHORS.get(n)
    mismatched = [v for v in expected_values(n, c) if _squash(v) not in body]
    return {
        "missing": missing_fields(c)[n],
        "mismatched": mismatched,
        "wrong_template": bool(anchor and _squash(anchor) not in body),
    }


# ------------------------------------------------------------------ сақтау
def _store_root() -> Path:
    root = get_settings().practice_dir
    root.mkdir(parents=True, exist_ok=True)
    return root


def _abs(rel: str) -> Path:
    root = _store_root().resolve()
    path = (root / rel).resolve()
    if root not in path.parents:
        raise AppError(404, "Файл табылмады.")
    return path


def _meta(row) -> dict:
    return {
        "id": row["id"], "doc_no": row["doc_no"], "version": row["version"], "size": row["size"],
        "submitted": bool(row["submitted"]), "created_at": row["created_at"],
        "missing_fields": json.loads(row["missing_fields"] or "[]"),
    }


def _target(conn, user: dict, student_id: Optional[int]) -> int:
    if user["role"] == "student":
        return user["id"]
    if user["role"] not in STAFF_ROLES:
        raise AppError(403, "Бұл әрекетке рұқсатыңыз жоқ.")
    if student_id is None:
        raise AppError(400, "Студентті көрсетіңіз (student_id).")
    if conn.execute("SELECT 1 FROM users WHERE id=? AND role='student'", (student_id,)).fetchone() is None:
        raise AppError(404, "Студент табылмады.")
    access.require_student_access(conn, user, student_id)
    return student_id


def _status(conn, student_id: int, doc_no: int) -> str:
    row = conn.execute("SELECT status FROM practice_doc_status WHERE user_id=? AND doc_no=?",
                       (student_id, doc_no)).fetchone()
    return row["status"] if row else "draft"


def save_file(conn, user: dict, doc_no: int, content: bytes, submit: bool = False) -> dict:
    """Студент браузерде жасаған DOCX-ті сақтайды. submit=True - тексеруге жібереді (бос өріс болмауы шарт).
    Қабылданған құжат бекітіледі - оны ауыстыруға болмайды. Бірдей файл қайта жүктелсе, жаңа нұсқа ашылмайды."""
    if user["role"] != "student":
        raise AppError(403, "Құжатты тек студент жүктейді.")
    check_doc_no(doc_no)
    sid = user["id"]
    if _status(conn, sid, doc_no) == "accepted":
        raise AppError(409, "Құжат оқытушымен қабылданған, оны ауыстыруға болмайды.")
    text = docx_text(content)
    ctx = build_ctx(conn, sid)
    check = check_document(doc_no, ctx, text)
    if check["wrong_template"]:
        raise AppError(400, f"Бұл файл «{doc_title(doc_no)}» құжатына ұқсамайды.")
    if submit and check["missing"]:
        raise AppError(422, "Тексеруге жіберу мүмкін емес, толтырылмаған өрістер: " + ", ".join(check["missing"]))
    if submit and check["mismatched"]:
        raise AppError(422, "Құжаттағы деректер сақталған профильмен сәйкес емес (алдымен деректерді сақтаңыз): "
                       + ", ".join(v[:60] for v in check["mismatched"][:5]))

    digest = content_digest(content)
    last = conn.execute("SELECT * FROM practice_doc_files WHERE user_id=? AND doc_no=? ORDER BY version DESC LIMIT 1",
                        (sid, doc_no)).fetchone()
    written: Optional[Path] = None
    try:
        if last is not None and last["sha256"] == digest:
            if submit and not last["submitted"]:
                conn.execute("UPDATE practice_doc_files SET submitted=1 WHERE id=?", (last["id"],))
            row_id = last["id"]
        else:
            version = (last["version"] + 1) if last else 1
            rel = f"{sid}/{doc_no:02d}_v{version}.docx"
            written = _abs(rel)
            written.parent.mkdir(parents=True, exist_ok=True)
            written.write_bytes(content)
            row_id = conn.execute(
                "INSERT INTO practice_doc_files(user_id, doc_no, version, file_path, size, sha256, submitted, "
                "missing_fields, created_by) VALUES (?,?,?,?,?,?,?,?,?)",
                (sid, doc_no, version, rel, len(content), digest, int(submit),
                 json.dumps(check["missing"], ensure_ascii=False), user["id"])).lastrowid
        if submit:
            row = conn.execute("SELECT teacher_comment FROM practice_doc_status WHERE user_id=? AND doc_no=?",
                               (sid, doc_no)).fetchone()
            conn.execute(
                "INSERT INTO practice_doc_status(user_id, doc_no, status, teacher_comment) VALUES (?,?,?,?) "
                "ON CONFLICT(user_id, doc_no) DO UPDATE SET status=excluded.status, "
                "updated_at=datetime('now','localtime')",
                (sid, doc_no, "submitted", row["teacher_comment"] if row else ""))
        conn.commit()
    except Exception:
        conn.rollback()
        if written is not None and written.exists():
            written.unlink()
        raise
    saved = conn.execute("SELECT * FROM practice_doc_files WHERE id=?", (row_id,)).fetchone()
    logger.info("Практика құжаты сақталды: student_id=%s, құжат=%s, нұсқа=%s, жіберілді=%s",
                sid, doc_no, saved["version"], submit)
    out = _meta(saved)
    out.update({"status": _status(conn, sid, doc_no), "mismatched": check["mismatched"]})
    return out


def files_summary(conn, student_id: int) -> Dict[str, dict]:
    """Әр құжаттың соңғы нұсқасы және соңғы жіберілген нұсқасы (оқытушы әдепкіде жіберілгенін ашады)."""
    rows = conn.execute("SELECT * FROM practice_doc_files WHERE user_id=? ORDER BY doc_no, version",
                        (student_id,)).fetchall()
    out: Dict[str, dict] = {}
    for r in rows:
        item = out.setdefault(str(r["doc_no"]), {"latest": None, "submitted": None, "versions": 0})
        item["latest"] = _meta(r)
        item["versions"] += 1
        if r["submitted"]:
            item["submitted"] = _meta(r)
    return out


def versions(conn, user: dict, doc_no: int, student_id: Optional[int]) -> List[dict]:
    check_doc_no(doc_no)
    sid = _target(conn, user, student_id)
    rows = conn.execute("SELECT * FROM practice_doc_files WHERE user_id=? AND doc_no=? ORDER BY version DESC",
                        (sid, doc_no)).fetchall()
    return [_meta(r) for r in rows]


def _pick(conn, user: dict, doc_no: int, student_id: Optional[int], version: Optional[int]):
    check_doc_no(doc_no)
    sid = _target(conn, user, student_id)
    if version is not None:
        row = conn.execute("SELECT * FROM practice_doc_files WHERE user_id=? AND doc_no=? AND version=?",
                           (sid, doc_no, version)).fetchone()
    else:
        # оқытушы / әкімші - соңғы жіберілген нұсқа (болмаса соңғысы); студент - өзінің соңғы нұсқасы
        order = "submitted DESC, version DESC" if user["role"] in STAFF_ROLES else "version DESC"
        row = conn.execute(f"SELECT * FROM practice_doc_files WHERE user_id=? AND doc_no=? ORDER BY {order} LIMIT 1",
                           (sid, doc_no)).fetchone()
    if row is None:
        raise AppError(404, "Бұл құжат серверге әлі жүктелмеген.")
    path = _abs(row["file_path"])
    if not path.is_file():
        logger.error("Практика файлы дискіде жоқ: %s", row["file_path"])
        raise AppError(404, "Файл табылмады.")
    return row, path, sid


def _download_name(conn, sid: int, doc_no: int, version: int, ext: str) -> str:
    name = conn.execute("SELECT full_name FROM users WHERE id=?", (sid,)).fetchone()["full_name"]
    safe = re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_") or "student"
    return f"{doc_file_name(doc_no)}_{safe}_v{version}.{ext}"


def get_docx(conn, user: dict, doc_no: int, student_id: Optional[int] = None,
             version: Optional[int] = None) -> Tuple[Path, str]:
    row, path, sid = _pick(conn, user, doc_no, student_id, version)
    return path, _download_name(conn, sid, doc_no, row["version"], "docx")


def find_soffice() -> Optional[str]:
    configured = get_settings().soffice_path
    if configured:
        return configured if Path(configured).exists() or shutil.which(configured) else None
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for candidate in (r"C:\Program Files\LibreOffice\program\soffice.exe",       # Windows әдепкі орны
                      r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
                      "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if Path(candidate).is_file():
            return candidate
    return None


def convert_to_pdf(docx_path: Path, timeout: int = 120) -> Path:
    """LibreOffice арқылы DOCX -> PDF. Нәтиже DOCX жанында кэштеледі (нұсқа өзгермейді, сондықтан PDF те өзгермейді)."""
    pdf_path = docx_path.with_suffix(".pdf")
    if pdf_path.is_file() and pdf_path.stat().st_size > 0:
        return pdf_path
    exe = find_soffice()
    if not exe:
        raise AppError(503, "PDF түрлендіргіш (LibreOffice) серверде орнатылмаған. Word (.docx) нұсқасын жүктеңіз.")
    with _PDF_LOCK, tempfile.TemporaryDirectory(prefix="ep_pdf_") as tmp:
        tmp_path = Path(tmp)
        src = tmp_path / "doc.docx"
        shutil.copy2(docx_path, src)
        cmd = [exe, f"-env:UserInstallation={(tmp_path / 'profile').as_uri()}", "--headless", "--norestore",
               "--convert-to", "pdf", "--outdir", str(tmp_path), str(src)]
        try:
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.error("PDF түрлендіру сәтсіз: %s", exc)
            raise AppError(503, "PDF жасау сәтсіз аяқталды. Word (.docx) нұсқасын жүктеңіз.")
        out = tmp_path / "doc.pdf"
        if not out.is_file() or out.stat().st_size == 0:
            logger.error("PDF түрлендіру нәтиже бермеді: %s", docx_path.name)
            raise AppError(503, "PDF жасау сәтсіз аяқталды. Word (.docx) нұсқасын жүктеңіз.")
        shutil.move(str(out), pdf_path)
    return pdf_path


def get_pdf(conn, user: dict, doc_no: int, student_id: Optional[int] = None,
            version: Optional[int] = None) -> Tuple[Path, str]:
    row, path, sid = _pick(conn, user, doc_no, student_id, version)
    return convert_to_pdf(path), _download_name(conn, sid, doc_no, row["version"], "pdf")

