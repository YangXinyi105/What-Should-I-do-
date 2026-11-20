"""Passwords and sessions, using only the Python standard library.

- Passwords are stored as PBKDF2-HMAC-SHA256 hashes with a random salt per user
  (OWASP-recommended key stretching), never in plain text.
- Session tokens are random 256-bit values; only their SHA-256 hash is stored,
  so a leaked database cannot be used to hijack sessions.
- Repeated failed logins for a username are throttled to slow down guessing.
"""
import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone

ITERATIONS = 200_000
SESSION_DAYS = 7
MAX_FAILURES = 5
LOCKOUT_SECONDS = 300

_failures = {}   # username -> (count, first_failure_time); in memory is enough for an MVP


def hash_password(password, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return digest.hex(), salt.hex()


def verify_password(password, digest_hex, salt_hex):
    if not digest_hex or not salt_hex:
        return False
    candidate, _ = hash_password(password, salt_hex)
    return hmac.compare_digest(candidate, digest_hex)


def _token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(conn, user_id):
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                 (_token_hash(token), user_id, expires.isoformat(timespec="seconds")))
    return token


def user_id_for(conn, token):
    if not token:
        return None
    row = conn.execute("SELECT user_id, expires_at FROM sessions WHERE token_hash = ?",
                       (_token_hash(token),)).fetchone()
    if row is None:
        return None
    if datetime.fromisoformat(row["expires_at"]) < datetime.now(timezone.utc):
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
        return None
    return row["user_id"]


def end_session(conn, token):
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def is_locked(username):
    count, first = _failures.get(username.lower(), (0, 0.0))
    if count >= MAX_FAILURES and time.time() - first < LOCKOUT_SECONDS:
        return True
    if time.time() - first >= LOCKOUT_SECONDS:
        _failures.pop(username.lower(), None)
    return False


def record_failure(username):
    count, first = _failures.get(username.lower(), (0, time.time()))
    _failures[username.lower()] = (count + 1, first)


def clear_failures(username):
    _failures.pop(username.lower(), None)
