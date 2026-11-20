"""Database versions identify feedback semantics, not just table layouts."""
import sqlite3

import pytest

from freehour import db


def test_fresh_database_is_marked_v4_and_keeps_seed_sources(tmp_path):
    path = tmp_path / "fresh.db"
    db.init_db(path, synthetic_users=1)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 180
        assert conn.execute("SELECT COUNT(*) FROM users WHERE is_synthetic = 1").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM users WHERE username = ?", (db.DEMO_USERNAME,)).fetchone()[0] == 1
        assert conn.execute("SELECT DISTINCT source FROM ratings").fetchall() == [("synthetic",)]


def test_existing_empty_database_can_be_initialized(tmp_path):
    path = tmp_path / "empty.db"
    with sqlite3.connect(path):
        pass
    db.init_db(path, synthetic_users=0)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_legacy_database_is_rejected_before_any_write(tmp_path):
    path = tmp_path / "legacy.db"
    # The v3 schema is identical but its stored tag weights already include feedback.
    with sqlite3.connect(path) as conn:
        conn.executescript(db.SCHEMA)
        conn.execute("INSERT INTO users (id, username, created_at) VALUES (1, 'legacy_user', 'old')")
        conn.execute("INSERT INTO user_tags VALUES (1, 'walking', 0.6, 'manual')")
        conn.execute("INSERT INTO activities VALUES (9, '{}')")
        conn.execute("INSERT INTO reactions VALUES (1, 9, 'like', 0, 'old')")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="Database version 0.*v4"):
        db.init_db(path, synthetic_users=0)
    assert path.read_bytes() == before
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert conn.execute("SELECT weight FROM user_tags").fetchone()[0] == 0.6


def test_v4_database_reopens_without_changing_data(tmp_path):
    path = tmp_path / "current.db"
    db.init_db(path, synthetic_users=0)
    before = path.read_bytes()
    db.init_db(path, synthetic_users=10)
    assert path.read_bytes() == before
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_unknown_future_database_is_rejected_without_writes(tmp_path):
    path = tmp_path / "future.db"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 99")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="Database version 99.*v4"):
        db.init_db(path, synthetic_users=0)
    assert path.read_bytes() == before
