import sqlite3

from app import config
from app.database import (DEFAULT_WEIGHTS, connection, get_conn, init_db, load_weights, migrate_legacy_layout,
                          save_weights)


def tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_init_creates_all_tables_and_indexes(db):
    assert {"users", "portfolios", "artifacts", "ai_evaluations", "settings", "practice_profiles",
            "practice_diary", "practice_doc_status"} <= tables(db)
    idx = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "idx_portfolios_user" in idx and "idx_portfolios_status" in idx
    assert db.execute("PRAGMA user_version").fetchone()[0] >= 2


def test_demo_users_seeded_in_development(db):
    roles = {r["email"]: r["role"] for r in db.execute("SELECT email, role FROM users")}
    assert roles == {"admin@aogu.kz": "admin", "teacher@aogu.kz": "teacher", "student@aogu.kz": "student"}


def test_no_demo_users_in_production(isolated_env, monkeypatch):
    monkeypatch.setenv("EPORTFOLIO_ENV", "production")
    init_db()
    with connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_init_is_idempotent_and_keeps_data(db):
    db.execute("INSERT INTO users(full_name,email,password_hash,role) VALUES ('Test User','t@x.kz','h','student')")
    db.commit()
    init_db()
    init_db()
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 4


def test_foreign_keys_enforced(db):
    import pytest
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO portfolios(user_id,title,category,level,ai_score) VALUES (999,'x','science','university',1)")


def test_old_schema_gets_new_columns_without_data_loss(isolated_env):
    s = config.get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    old = sqlite3.connect(s.db_path)
    old.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL, role TEXT NOT NULL, group_name TEXT NOT NULL DEFAULT '');
        CREATE TABLE portfolios (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '', category TEXT NOT NULL, level TEXT NOT NULL,
            completeness REAL NOT NULL DEFAULT 0.6, ai_score REAL NOT NULL, teacher_score REAL,
            status TEXT NOT NULL DEFAULT 'pending', teacher_comment TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
        CREATE TABLE ai_evaluations (id INTEGER PRIMARY KEY AUTOINCREMENT, portfolio_id INTEGER NOT NULL,
            score REAL NOT NULL, confidence REAL NOT NULL, feedback TEXT NOT NULL DEFAULT '');
        INSERT INTO users(full_name,email,password_hash,role) VALUES ('Old User','o@x.kz','h','student');
        INSERT INTO portfolios(user_id,title,category,level,ai_score) VALUES (1,'Old','science','regional',12.5);
        INSERT INTO ai_evaluations(portfolio_id,score,confidence) VALUES (1,12.5,0.8);
    """)
    old.commit(); old.close()
    init_db()
    with connection() as conn:
        p = conn.execute("SELECT * FROM portfolios").fetchone()
        assert p["ai_score"] == 12.5 and p["quality_factor"] == 1.0
        assert conn.execute("SELECT engine FROM ai_evaluations").fetchone()["engine"] == ""
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1  # демо қосылмады: пайдаланушы бар


def test_weights_default_and_save_load(db):
    assert load_weights() == DEFAULT_WEIGHTS
    save_weights({"science": 0.5, "olympiad": 0.2, "project": 0.2, "social": 0.1})
    assert load_weights()["science"] == 0.5


def test_legacy_layout_migration_copies_not_moves(isolated_env, tmp_path):
    legacy = tmp_path / "legacy"
    (legacy / "uploads").mkdir(parents=True)
    src = sqlite3.connect(legacy / "eportfolio.db")
    src.execute("CREATE TABLE marker(x)"); src.commit(); src.close()
    (legacy / "uploads" / "a.pdf").write_bytes(b"%PDF-1")
    (legacy / "uploads" / ".gitkeep").write_text("")
    s = config.get_settings()
    migrate_legacy_layout(s, legacy)
    assert s.db_path.exists() and (s.upload_dir / "a.pdf").exists() and not (s.upload_dir / ".gitkeep").exists()
    assert (legacy / "eportfolio.db").exists() and (legacy / "uploads" / "a.pdf").exists()
    c = sqlite3.connect(s.db_path)
    assert "marker" in {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    c.close()
    # екінші шақыру бар дерекқорды бүлдірмейді
    s.db_path.write_bytes(s.db_path.read_bytes())
    migrate_legacy_layout(s, legacy)
