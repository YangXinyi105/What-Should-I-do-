"""Database versions identify feedback semantics, not just table layouts."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from freehour import auth, db
from freehour.app import create_app
from tests.conftest import HEADERS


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


def test_parallel_first_start_seeds_once(tmp_path):
    path = tmp_path / "shared.db"
    gate = Barrier(2)

    def initialise():
        gate.wait(timeout=5)
        db.init_db(path, synthetic_users=2)

    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(initialise) for _ in range(2)]
        for task in tasks:
            task.result(timeout=10)
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 3
        assert c.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 180


def test_v4_upgrade_preserves_private_accounts_and_disables_pending_consent(tmp_path):
    path = tmp_path / "existing.db"
    db.init_db(path, synthetic_users=0)
    # Recreate an older v4 file with a private account that happens to use the demo name.
    with sqlite3.connect(path) as c:
        c.execute("DROP TABLE login_failures")
        digest, salt = auth.hash_password("existing-member-password")
        c.execute("UPDATE users SET password_hash = ?, salt = ?, onboarded = 0, personalised = 1 "
                  "WHERE username = ?", (digest, salt, db.DEMO_USERNAME))
    app = create_app(path)
    client = app.test_client()
    assert client.post("/api/demo", headers=HEADERS).status_code == 404
    member = client.post("/api/login", headers=HEADERS,
                         json={"username": db.DEMO_USERNAME, "password": "existing-member-password"})
    data = member.get_json()["user"]
    assert not data["demo"] and not data["personalised"] and not data["onboarded"]
    assert client.get("/api/insights").get_json()["dataset"]["real_users"] == 1


def test_staged_reset_preserves_original_after_seed_error(tmp_path, monkeypatch):
    import run

    path = tmp_path / "freehour.db"
    db.init_db(path, synthetic_users=0)
    before = path.read_bytes()

    def failed_seed(staged):
        staged.write_bytes(b"incomplete import")
        raise ValueError("could not seed")

    monkeypatch.setattr(run, "create_app", failed_seed)
    with pytest.raises(ValueError, match="could not seed"):
        run.open_local_app(path, reset=True)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_port_is_reserved_before_reset(tmp_path, monkeypatch):
    import socket
    import sys
    import run

    path = tmp_path / "instance" / "freehour.db"
    db.init_db(path, synthetic_users=0)
    before = path.read_bytes()
    monkeypatch.setattr(run, "__file__", str(tmp_path / "run.py"))
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        monkeypatch.setattr(sys, "argv", ["run.py", "--reset", "--port", str(occupied.getsockname()[1])])
        with pytest.raises(SystemExit):
            run.main()
    assert path.read_bytes() == before


def test_reset_uses_rebuilt_database_for_future_requests(tmp_path):
    import run

    path = tmp_path / "instance" / "freehour.db"
    first = run.open_local_app(path).test_client()
    assert first.post("/api/register", headers=HEADERS,
                      json={"username": "old_account", "password": "test-password"}).status_code == 201
    reset = run.open_local_app(path, reset=True)
    assert reset.config["DB_PATH"] == str(path)
    client = reset.test_client()
    assert client.get("/api/insights").get_json()["dataset"]["real_users"] == 0
    assert client.post("/api/demo", headers=HEADERS).get_json()["user"]["demo"]
    assert list(path.parent.iterdir()) == [path]


def test_catalogue_can_retire_an_onboarding_and_demo_activity(tmp_path, monkeypatch):
    activities = [item for item in db.load_activities() if item["id"] != 1]
    monkeypatch.setattr(db, "load_activities", lambda: activities)
    app = create_app(tmp_path / "custom.db", synthetic_users=2)
    client = app.test_client()
    sample = client.get("/api/meta").get_json()["quick_rate"]
    assert sample and all(activity["id"] != 1 for activity in sample)
    assert client.post("/api/demo", headers=HEADERS).get_json()["user"]["demo"]
    assert client.get("/api/insights").get_json()["dataset"]["activities"] == len(activities)


def test_cli_reports_damaged_database_without_overwriting_it(tmp_path, monkeypatch, capsys):
    import sys
    import run

    path = tmp_path / "instance" / "freehour.db"
    path.parent.mkdir()
    original = b"database file damaged during manual copy"
    path.write_bytes(original)
    monkeypatch.setattr(run, "__file__", str(tmp_path / "run.py"))
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", "0"])
    with pytest.raises(SystemExit) as failure:
        run.main()
    assert failure.value.code == 1 and path.read_bytes() == original
    message = capsys.readouterr().err
    assert "FreeHour could not start" in message and "backup" in message and "Traceback" not in message


@pytest.mark.parametrize("foreign_owner", [0, 123456])
def test_foreign_v4_database_is_refused_before_writes(tmp_path, foreign_owner):
    path = tmp_path / "other.db"
    with sqlite3.connect(path) as c:
        c.execute("PRAGMA user_version = 4")
        c.execute(f"PRAGMA application_id = {foreign_owner}")
        c.execute("CREATE TABLE unrelated (value TEXT)")
        c.execute("INSERT INTO unrelated VALUES ('preserve me')")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="identify.*FreeHour"):
        db.init_db(path)
    assert path.read_bytes() == before


def test_unmarked_freehour_v4_is_recognised_without_reseeding(tmp_path):
    path = tmp_path / "legacy-v4.db"
    db.init_db(path, synthetic_users=0)
    with sqlite3.connect(path) as c:
        c.execute("PRAGMA application_id = 0")
        c.execute("UPDATE users SET prefs = '{}' WHERE username = 'demo'")
    db.init_db(path, synthetic_users=10)
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA application_id").fetchone()[0] == db.APPLICATION_ID
        assert c.execute("SELECT username, prefs FROM users").fetchall() == [("demo", "{}")]
