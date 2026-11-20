"""SQLite storage: schema, seeding and small query helpers.

SQLite keeps the project zero-configuration (the database is one file in
instance/), which matters for handover: a marker or a future team only needs
Python to run FreeHour. All queries use parameters - never string formatting -
so user input cannot change the SQL (no injection).
"""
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
"""

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "freehour-demo"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path, synthetic_users=300):
    """Create the schema and, on first run, load the catalogue and seed data."""
    version = 0
    if Path(path).exists():
        # v3 stored already-adjusted tag weights. Inspect without opening a writer.
        readonly = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            version = readonly.execute("PRAGMA user_version").fetchone()[0]
            initialized = readonly.execute(
                "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1").fetchone() is not None
        finally:
            readonly.close()
        if version != 4 and (version != 0 or initialized):
            raise ValueError(
                f"Database version {version} cannot be opened by FreeHour v4. "
                "The database was left unchanged. Use its original app version to read/export it, "
                "or start v4 in a separate folder with a new database.")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        if version == 0:
            # Mark the new schema even if seeding fails, so a safe retry is possible.
            conn.execute("PRAGMA user_version = 4")
        # Catalogue, simulated ratings and the demo account form one import.
        with conn:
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
    """A ready-made account with some history, used in the demonstration video."""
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
    ratings = {1: 5, 41: 5, 2: 5, 61: 4, 79: 4, 80: 4, 97: 2, 29: 2}
    conn.executemany("INSERT INTO ratings VALUES (?, ?, ?, 'synthetic', ?)",
                     [(uid, a, r, now()) for a, r in ratings.items()])
    reactions = [(44, "like", 0), (106, "dislike", 0), (42, None, 1), (149, None, 1)]
    conn.executemany("INSERT INTO reactions VALUES (?, ?, ?, ?, ?)",
                     [(uid, a, react, saved, now()) for a, react, saved in reactions])


def all_activities(conn):
    return [json.loads(r["data"]) for r in conn.execute("SELECT data FROM activities ORDER BY id")]


def all_ratings(conn):
    return [(r["user_id"], r["activity_id"], r["rating"])
            for r in conn.execute("SELECT user_id, activity_id, rating FROM ratings")]
