"""SQLite schema, atomic catalogue import and deterministic rating queries."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import auth
from .catalogue import load_activities, load_vocabulary, validate
from .synthetic import generate

SCHEMA = """
CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY,
    data TEXT NOT NULL                      -- the activity as JSON (see catalogue.py)
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    salt TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 0,
    personalised INTEGER NOT NULL DEFAULT 1,
    onboarded INTEGER NOT NULL DEFAULT 0,
    prefs TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_tags (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    weight REAL NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('quiz', 'manual', 'feedback', 'removed')),
    PRIMARY KEY (user_id, tag)
);
CREATE TABLE IF NOT EXISTS ratings (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    activity_id INTEGER NOT NULL REFERENCES activities(id),
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    source TEXT NOT NULL CHECK (source IN ('synthetic', 'user')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, activity_id)
);
CREATE TABLE IF NOT EXISTS reactions (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    activity_id INTEGER NOT NULL REFERENCES activities(id),
    reaction TEXT CHECK (reaction IN ('like', 'dislike')),
    saved INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, activity_id)
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ratings_activity ON ratings(activity_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);
-- Earlier v4 builds enabled personalisation at registration. Apply this correction
-- once, before the first installation of the persistent login limiter.
UPDATE users SET personalised = 0 WHERE onboarded = 0 AND personalised != 0
    AND NOT EXISTS (SELECT 1 FROM sqlite_master WHERE name = 'login_failures');
DELETE FROM reactions WHERE reaction IS NULL AND saved = 0
    AND NOT EXISTS (SELECT 1 FROM sqlite_master WHERE name = 'login_failures');
CREATE TABLE IF NOT EXISTS login_failures (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    attempts INTEGER NOT NULL,
    first_failure REAL NOT NULL
);
-- All workers see the same revision, including after a cascading account deletion.
CREATE TABLE IF NOT EXISTS rating_revision (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    revision INTEGER NOT NULL
);
INSERT OR IGNORE INTO rating_revision VALUES (1, 0);
CREATE TRIGGER IF NOT EXISTS ratings_insert AFTER INSERT ON ratings
BEGIN UPDATE rating_revision SET revision = revision + 1; END;
CREATE TRIGGER IF NOT EXISTS ratings_update AFTER UPDATE ON ratings
BEGIN UPDATE rating_revision SET revision = revision + 1; END;
CREATE TRIGGER IF NOT EXISTS ratings_delete AFTER DELETE ON ratings
BEGIN UPDATE rating_revision SET revision = revision + 1; END;
"""

APPLICATION_ID = int.from_bytes(b"FHR1", byteorder="big")
CORE_TABLES = {"activities", "users", "user_tags", "ratings", "reactions", "sessions"}
DEMO_USERNAME = "demo"
DEMO_PASSWORD = "freehour-demo"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path, *, existing=False):
    """Only initialisation may create a database. Requests must reopen an existing file."""
    target = Path(path).absolute().as_uri() + "?mode=rw" if existing else path
    conn = sqlite3.connect(target, uri=existing)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path, synthetic_users=300):
    """Create the schema and, on first run, load the catalogue and seed data."""
    version = 0
    owner = 0
    if Path(path).exists():
        # v3 stored already-adjusted tag weights. Inspect without opening a writer.
        readonly = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            readonly.execute("BEGIN")
            version = readonly.execute("PRAGMA user_version").fetchone()[0]
            owner = readonly.execute("PRAGMA application_id").fetchone()[0]
            objects = readonly.execute(
                "SELECT name, type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            tables = {name for name, kind in objects if kind == "table"}
        finally:
            readonly.close()
        # Older FreeHour files have application_id 0. A version number by itself
        # is shared with unrelated SQLite applications and cannot identify our database.
        if owner not in (0, APPLICATION_ID) or (version == 4 and not CORE_TABLES.issubset(tables)):
            raise ValueError("Cannot identify a complete FreeHour database. The file was left unchanged. "
                             "Check its location or restore a verified FreeHour backup.")
        if version != 4 and (version != 0 or objects):
            raise ValueError(
                f"Database version {version} cannot be opened by FreeHour v4. "
                "The database was left unchanged. Use its original app version to read/export it, "
                "or start v4 in a separate folder with a new database.")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        # Publish the schema and its version together. Keep an empty, valid schema if
        # seeding fails, then serialize initial imports across simultaneous launches.
        set_version = "PRAGMA user_version = 4;" if version == 0 else ""
        set_owner = f"PRAGMA application_id = {APPLICATION_ID};" if owner == 0 else ""
        conn.executescript(f"BEGIN IMMEDIATE;\n{SCHEMA}\n{set_version}\n{set_owner}\nCOMMIT;")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 0:
                _seed(conn, synthetic_users)
    finally:
        conn.close()


def _seed(conn, synthetic_users):
    activities = load_activities()
    vocab = load_vocabulary()
    problems = validate(activities, vocab)
    if problems:
        raise ValueError("Invalid activity catalogue:\n" + "\n".join(problems))
    conn.executemany("INSERT INTO activities (id, data) VALUES (?, ?)",
                     [(a["id"], json.dumps(a, ensure_ascii=False)) for a in activities])

    users, ratings = generate(activities, vocab["tags"], n_users=synthetic_users)
    stamp = now()
    ids = {}
    for u in users:
        cur = conn.execute(
            "INSERT INTO users (username, is_synthetic, onboarded, prefs, created_at) VALUES (?, 1, 1, ?, ?)",
            (u["username"], json.dumps({"persona": u["persona"]}), stamp))
        ids[u["index"]] = cur.lastrowid
    conn.executemany(
        "INSERT INTO ratings (user_id, activity_id, rating, source, created_at) VALUES (?, ?, ?, 'synthetic', ?)",
        [(ids[u], aid, r, stamp) for u, aid, r in ratings])
    _create_demo_user(conn)


def _create_demo_user(conn):
    """Seed public sample history against the activities available in this catalogue."""
    digest, salt = auth.hash_password(DEMO_PASSWORD)
    prefs = {"energy": 2, "setting": "any", "budget": "medium"}
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, salt, onboarded, prefs, created_at) VALUES (?, ?, ?, 1, ?, ?)",
        (DEMO_USERNAME, digest, salt, json.dumps(prefs), now()))
    uid = cur.lastrowid
    tags = {"photography": 0.9, "nature": 0.8, "local-culture": 0.7, "street-food": 0.6,
            "history": 0.5, "board-games": 0.5}
    conn.executemany("INSERT INTO user_tags VALUES (?, ?, ?, 'quiz')",
                     [(uid, t, w) for t, w in tags.items()])
    available = {row[0] for row in conn.execute("SELECT id FROM activities")}
    ratings = {1: 5, 41: 5, 2: 5, 61: 4, 79: 4, 80: 4, 97: 2, 29: 2}
    conn.executemany("INSERT INTO ratings VALUES (?, ?, ?, 'synthetic', ?)",
                     [(uid, a, r, now()) for a, r in ratings.items() if a in available])
    reactions = [(44, "like", 0), (106, "dislike", 0), (42, None, 1), (149, None, 1)]
    conn.executemany("INSERT INTO reactions VALUES (?, ?, ?, ?, ?)",
                     [(uid, a, react, saved, now()) for a, react, saved in reactions if a in available])


def all_activities(conn):
    return [json.loads(r["data"]) for r in conn.execute("SELECT data FROM activities ORDER BY id")]


def all_ratings(conn):
    return [(r["user_id"], r["activity_id"], r["rating"])
            for r in conn.execute("SELECT user_id, activity_id, rating FROM ratings ORDER BY user_id, activity_id")]
