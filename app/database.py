# database.py - SQLite: байланыс, схема, жеңіл миграция, демо-аккаунттар, салмақтар
from __future__ import annotations

import json
import logging
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from .config import BASE_DIR, Settings, get_settings
from .security import hash_password

logger = logging.getLogger("eportfolio.db")

DEFAULT_WEIGHTS = {"science": 0.35, "olympiad": 0.30, "project": 0.25, "social": 0.10}
DEFAULT_AI_PARAMS = {
    "level_multipliers": {"university": 1.0, "regional": 1.2, "republican": 1.5, "international": 2.0},
    "bonus_step": 5.0,
    "bonus_max": 15.0,
}
SCHEMA_VERSION = 6

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student','teacher','admin')),
    group_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS portfolios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL,
    level TEXT NOT NULL,
    completeness REAL NOT NULL DEFAULT 0.6,
    ai_score REAL NOT NULL,
    teacher_score REAL,
    status TEXT NOT NULL DEFAULT 'pending',
    teacher_comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    raw_text TEXT NOT NULL DEFAULT '',
    hash TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    score REAL NOT NULL,
    confidence REAL NOT NULL,
    feedback TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS practice_profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    specialty TEXT NOT NULL DEFAULT '',
    faculty TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    course TEXT NOT NULL DEFAULT '',
    grp TEXT NOT NULL DEFAULT '',
    semester TEXT NOT NULL DEFAULT '',
    uni_supervisor TEXT NOT NULL DEFAULT '',
    inst_id INTEGER NOT NULL DEFAULT 2,
    org_name TEXT NOT NULL DEFAULT '',
    org_kind TEXT NOT NULL DEFAULT '',
    org_kind_full TEXT NOT NULL DEFAULT '',
    org_head TEXT NOT NULL DEFAULT '',
    org_supervisor TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT 'Ақтөбе',
    start_date TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    intro_text TEXT NOT NULL DEFAULT '',
    sec_history TEXT NOT NULL DEFAULT '',
    sec_directions TEXT NOT NULL DEFAULT '',
    sec_structure TEXT NOT NULL DEFAULT '',
    sec_staff TEXT NOT NULL DEFAULT '',
    main_sections TEXT NOT NULL DEFAULT '[]',
    diary_part1 TEXT NOT NULL DEFAULT '',
    diary_part2 TEXT NOT NULL DEFAULT '',
    diary_part3 TEXT NOT NULL DEFAULT '',
    characteristic_text TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS practice_diary (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    work_date TEXT NOT NULL,
    entry_text TEXT NOT NULL DEFAULT '',
    checked INTEGER NOT NULL DEFAULT 0,
    teacher_comment TEXT NOT NULL DEFAULT '',
    UNIQUE(user_id, work_date)
);

CREATE TABLE IF NOT EXISTS document_validations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    requirements_key TEXT NOT NULL DEFAULT '',
    requirements_version TEXT NOT NULL DEFAULT '',
    engine TEXT NOT NULL DEFAULT '',
    is_fallback INTEGER NOT NULL DEFAULT 0,
    error_note TEXT NOT NULL DEFAULT '',
    compliance_score REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT '',
    found_sections TEXT NOT NULL DEFAULT '[]',
    missing_sections TEXT NOT NULL DEFAULT '[]',
    errors TEXT NOT NULL DEFAULT '[]',
    recommendations TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    topic_match TEXT NOT NULL DEFAULT 'null',
    raw_response TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    created_by INTEGER,
    review_status TEXT NOT NULL DEFAULT 'pending',
    review_comment TEXT NOT NULL DEFAULT '',
    review_score REAL,
    reviewed_by INTEGER,
    reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS teacher_students (
    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    assigned_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (teacher_id, student_id)
);

CREATE TABLE IF NOT EXISTS portfolio_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    reviewer_id INTEGER,
    action TEXT NOT NULL,
    ai_score REAL,
    teacher_score REAL,
    final_score REAL,
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS practice_doc_status (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    doc_no INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    teacher_comment TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE(user_id, doc_no)
);

-- 6-этап: студент браузерде жасаған практика құжатының серверде сақталған нұсқалары (ешқашан қайта жазылмайды)
CREATE TABLE IF NOT EXISTS practice_doc_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    doc_no INTEGER NOT NULL,
    version INTEGER NOT NULL,
    file_path TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL,
    submitted INTEGER NOT NULL DEFAULT 0,
    missing_fields TEXT NOT NULL DEFAULT '[]',
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE(user_id, doc_no, version)
);

-- 6-этап: практика тапсырмалары (оқытушы береді немесе студент өзі қосады)
CREATE TABLE IF NOT EXISTS practice_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    due_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'todo',
    student_report TEXT NOT NULL DEFAULT '',
    teacher_comment TEXT NOT NULL DEFAULT '',
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS settings_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    old_value TEXT NOT NULL DEFAULT '',
    new_value TEXT NOT NULL DEFAULT '',
    changed_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_portfolios_user ON portfolios(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_portfolios_status ON portfolios(status)",
    "CREATE INDEX IF NOT EXISTS idx_artifacts_portfolio ON artifacts(portfolio_id)",
    "CREATE INDEX IF NOT EXISTS idx_ai_eval_portfolio ON ai_evaluations(portfolio_id)",
    "CREATE INDEX IF NOT EXISTS idx_teacher_students_student ON teacher_students(student_id)",
    "CREATE INDEX IF NOT EXISTS idx_reviews_portfolio ON portfolio_reviews(portfolio_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_docval_portfolio ON document_validations(portfolio_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_settings_history_key ON settings_history(key, id)",
    "CREATE INDEX IF NOT EXISTS idx_practice_files_doc ON practice_doc_files(user_id, doc_no, version)",
    "CREATE INDEX IF NOT EXISTS idx_practice_tasks_user ON practice_tasks(user_id, id)",
)

# Ескі дерекқорларға қосылатын бағандар (әдепкі мән ескі жазбалардың мінез-құлқын өзгертпейді)
ADDED_COLUMNS = (
    ("portfolios", "quality_factor", "REAL NOT NULL DEFAULT 1.0"),
    ("ai_evaluations", "engine", "TEXT NOT NULL DEFAULT ''"),
    ("users", "is_active", "INTEGER NOT NULL DEFAULT 1"),
    # 5-этап: мақұлдау сәтінде бекітілген ресми балл (салмақ/AI параметрлері өзгергенде өзгермейді)
    ("portfolios", "approved_score", "REAL"),
    # 6-этап: 2-құжаттағы (Нұсқау) факультет деканының аты-жөні - бұрын бос қалатын
    ("practice_profiles", "dean", "TEXT NOT NULL DEFAULT ''"),
)

DEMO_USERS = [
    ("Әкімші", "admin@aogu.kz", "admin123", "admin", ""),
    ("Байганова А.М.", "teacher@aogu.kz", "teacher123", "teacher", ""),
    ("Жақсылықова Рабиға", "student@aogu.kz", "student123", "student", "ЕТБҚ-31"),
]


def get_conn() -> sqlite3.Connection:
    settings = get_settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def connection() -> Iterator[sqlite3.Connection]:
    """with connection() as conn: ... - байланыс әрқашан жабылады."""
    conn = get_conn()
    try:
        yield conn
    finally:
        conn.close()


def migrate_legacy_layout(settings: Settings, legacy_dir: Optional[Path] = None) -> None:
    """1-нұсқаның түбірдегі eportfolio.db және uploads/ файлдарын data/ ішіне көшіреді (түпнұсқа қалады)."""
    legacy_dir = legacy_dir or BASE_DIR
    legacy_db = legacy_dir / "eportfolio.db"
    if legacy_db.exists() and not settings.db_path.exists() and legacy_db.resolve() != settings.db_path.resolve():
        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy_db, settings.db_path)
        logger.info("Ескі дерекқор data/ қалтасына көшірілді (түпнұсқа өзгертілмеді).")
    legacy_uploads = legacy_dir / "uploads"
    if legacy_uploads.is_dir():
        settings.upload_dir.mkdir(parents=True, exist_ok=True)
        if not any(settings.upload_dir.iterdir()):
            for item in legacy_uploads.iterdir():
                if item.is_file() and item.name != ".gitkeep":
                    shutil.copy2(item, settings.upload_dir / item.name)


def _ensure_column(cur: sqlite3.Cursor, table: str, column: str, ddl: str) -> None:
    existing = {row[1] for row in cur.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in existing:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        logger.info("Миграция: %s.%s бағаны қосылды", table, column)


def _backfill_v4(cur: sqlite3.Cursor) -> None:
    """3 -> 4 көшу: бұрын оқытушы барлық студентті көретін. Жұмысты бұзбау үшін бар оқытушыларға бар студенттерді
    бір рет тағайындаймыз (әкімші кейін қысқарта алады); бағалау тарихы қазіргі күйден бастау алады."""
    cur.execute("INSERT OR IGNORE INTO teacher_students(teacher_id, student_id) "
                "SELECT t.id, s.id FROM users t, users s WHERE t.role='teacher' AND s.role='student'")
    cur.execute("INSERT INTO portfolio_reviews(portfolio_id, action, ai_score, teacher_score, final_score, comment, created_at) "
                "SELECT id, status, ai_score, teacher_score, "
                "CASE WHEN status='rejected' THEN 0 ELSE COALESCE(teacher_score, ai_score) END, teacher_comment, created_at "
                "FROM portfolios WHERE status IN ('confirmed','rejected')")
    logger.info("Миграция v4: оқытушы-студент байлауы және бағалау тарихы құрылды")


def _backfill_v5(cur: sqlite3.Cursor) -> None:
    """4 -> 5 көшу: бұрын мақұлданған жетістіктердің қазіргі қорытынды балы ресми балл ретінде бекітіледі
    (көрсетілетін балл өзгермейді, тек бұдан кейінгі салмақ өзгерістері оған әсер етпейді)."""
    cur.execute("UPDATE portfolios SET approved_score = COALESCE(teacher_score, ai_score) "
                "WHERE status='confirmed' AND approved_score IS NULL")
    logger.info("Миграция v5: мақұлданған жетістіктердің ресми балы бекітілді")


def _assign_demo_students(cur: sqlite3.Cursor) -> None:
    cur.execute("INSERT OR IGNORE INTO teacher_students(teacher_id, student_id) "
                "SELECT t.id, s.id FROM users t, users s WHERE t.role='teacher' AND s.role='student'")


def init_db() -> None:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.practice_dir.mkdir(parents=True, exist_ok=True)
    migrate_legacy_layout(settings)

    conn = get_conn()
    try:
        cur = conn.cursor()
        had_users = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone() is not None
        old_version = cur.execute("PRAGMA user_version").fetchone()[0]
        cur.executescript(SCHEMA)
        for table, column, ddl in ADDED_COLUMNS:
            _ensure_column(cur, table, column, ddl)
        for stmt in INDEXES:
            cur.execute(stmt)

        if cur.execute("SELECT 1 FROM settings WHERE key='weights'").fetchone() is None:
            cur.execute("INSERT INTO settings(key, value) VALUES ('weights', ?)", (json.dumps(DEFAULT_WEIGHTS),))

        if cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            if settings.seed_demo_users:
                for name, email, pwd, role, grp in DEMO_USERS:
                    cur.execute(
                        "INSERT INTO users(full_name, email, password_hash, role, group_name) VALUES (?,?,?,?,?)",
                        (name, email, hash_password(pwd), role, grp),
                    )
                _assign_demo_students(cur)
                logger.warning("Демо-аккаунттар жасалды (admin/teacher/student). Өндірісте EPORTFOLIO_ENV=production қолданыңыз.")
            else:
                logger.warning("Пайдаланушылар жоқ және демо-аккаунттар өшірулі: әкімшіні қолмен қосыңыз.")

        if had_users and old_version < 4:
            _backfill_v4(cur)
        if had_users and old_version < 5:
            _backfill_v5(cur)

        cur.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    finally:
        conn.close()


def load_weights() -> dict:
    with connection() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key='weights'").fetchone()
    return json.loads(row["value"]) if row else dict(DEFAULT_WEIGHTS)


def load_ai_params() -> dict:
    """Әкімші баптаған AI бағалау параметрлері (жоқ өрістер әдепкімен толтырылады)."""
    with connection() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key='ai_params'").fetchone()
    params = json.loads(json.dumps(DEFAULT_AI_PARAMS))
    if row:
        try:
            saved = json.loads(row["value"])
            params["level_multipliers"].update(saved.get("level_multipliers", {}))
            params["bonus_step"] = saved.get("bonus_step", params["bonus_step"])
            params["bonus_max"] = saved.get("bonus_max", params["bonus_max"])
        except (ValueError, AttributeError):
            logger.error("ai_params баптауы бүлінген: әдепкі мәндер қолданылады")
    return params


def save_ai_params(params: dict) -> None:
    with connection() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES ('ai_params', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(params),),
        )
        conn.commit()


def save_weights(weights: dict) -> None:
    with connection() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES ('weights', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(weights),),
        )
        conn.commit()


# ------------------------------------------------------------------ 5-этап: жүйе параметрлері және өзгерістер тарихы
SYSTEM_PARAM_KEYS = ("validate_on_upload", "validator_max_runs")


def read_setting(conn, key: str):
    """settings кестесінен JSON мәнді оқиды (жоқ немесе бүлінген болса - None)."""
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["value"])
    except ValueError:
        logger.error("Баптау бүлінген: %s", key)
        return None


def write_setting(conn, key: str, value, changed_by: Optional[int] = None) -> None:
    """Мәнді жазады және ескі/жаңа мәнді settings_history-ге тіркейді. COMMIT жасамайды (шақырушы транзакциясы)."""
    old = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    new_json = json.dumps(value, ensure_ascii=False, sort_keys=True)
    conn.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, new_json))
    conn.execute("INSERT INTO settings_history(key, old_value, new_value, changed_by) VALUES (?,?,?,?)",
                 (key, old["value"] if old else "", new_json, changed_by))


def load_system_params(conn=None) -> dict:
    """Validator параметрлері: әкімші сақтаған мән .env/орта мәнінен басым. source - мән қайдан алынғаны."""
    settings = get_settings()
    params = {"validate_on_upload": settings.validate_on_upload, "validator_max_runs": settings.validator_max_runs}
    source = {k: "env" for k in params}
    try:
        if conn is None:
            with connection() as c:
                saved = read_setting(c, "system_params")
        else:
            saved = read_setting(conn, "system_params")
    except sqlite3.Error:
        saved = None
    if isinstance(saved, dict):
        for k in SYSTEM_PARAM_KEYS:
            if k in saved:
                params[k] = saved[k]
                source[k] = "admin"
    params["source"] = source
    return params

