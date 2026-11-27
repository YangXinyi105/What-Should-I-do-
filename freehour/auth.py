"""Password hashing, expiring cookie sessions, and per-account login throttling.

Security model:
- Passwords are derived with PBKDF2-HMAC-SHA256 (200,000 iterations) and a 16-byte random salt.
- Session tokens are random 256-bit URL-safe strings; only their SHA-256 digests are stored in SQLite.
- Failed logins are tracked per account and trigger a temporary lockout after repeated failures.
"""
import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone

ITERATIONS = 200_000       # PBKDF2-HMAC-SHA256 work factor
SESSION_DAYS = 7           # Fixed session lifetime in days
MAX_FAILURES = 5           # Consecutive failed login attempts allowed per window
LOCKOUT_SECONDS = 300      # 5-minute cooldown window for brute-force protection


def hash_password(password, salt_hex=None):
    """Derive a hex `(digest, salt)` pair using PBKDF2-HMAC-SHA256."""
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return digest.hex(), salt.hex()


def verify_password(password, digest_hex, salt_hex):
    """Verify `password` against stored hex credentials in constant time."""
    if not digest_hex or not salt_hex:
        return False
    candidate, _ = hash_password(password, salt_hex)
    return hmac.compare_digest(candidate, digest_hex)


def _token_hash(token):
    """Hash a raw session cookie token so database reads cannot leak live cookies."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(conn, user_id):
    """Issue a fresh session token for `user_id` and purge any expired session rows."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=SESSION_DAYS)
    # Opportunistic sweep via `idx_sessions_expiry` reclaims abandoned browser sessions.
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(timespec="seconds"),))
    conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                 (_token_hash(token), user_id, expires.isoformat(timespec="seconds")))
    return token


def user_id_for(conn, token):
    """Return the authenticated `user_id` for a non-expired session token, or `None`."""
    if not token:
        return None
    row = conn.execute("SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
                       (_token_hash(token), datetime.now(timezone.utc).isoformat(timespec="seconds"))).fetchone()
    return row["user_id"] if row else None


def end_session(conn, token):
    """Delete the server-side session record matching `token`, if present."""
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def is_locked(conn, user_id):
    """Return True if `user_id` has reached `MAX_FAILURES` within the active lockout window."""
    return conn.execute(
        "SELECT 1 FROM login_failures WHERE user_id = ? AND attempts >= ? AND first_failure > ?",
        (user_id, MAX_FAILURES, time.time() - LOCKOUT_SECONDS)).fetchone() is not None


def record_failure(conn, user_id):
    """Increment the failed-login counter, or start a fresh window if the previous one expired."""
    stamp = time.time()
    conn.execute(
        """INSERT INTO login_failures (user_id, attempts, first_failure) VALUES (?, 1, ?)
           ON CONFLICT(user_id) DO UPDATE SET
               attempts = CASE WHEN first_failure <= ? THEN 1 ELSE attempts + 1 END,
               first_failure = CASE WHEN first_failure <= ? THEN excluded.first_failure ELSE first_failure END""",
        (user_id, stamp, stamp - LOCKOUT_SECONDS, stamp - LOCKOUT_SECONDS))


def clear_failures(conn, user_id):
    """Reset failed-login tracking for `user_id` after a successful sign-in."""
    conn.execute("DELETE FROM login_failures WHERE user_id = ?", (user_id,))
