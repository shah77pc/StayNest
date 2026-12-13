"""StayNest authentication helpers: password hashing and cookie-backed sessions.

Python stdlib only. No project imports (db.py imports this module).
All SQL is parameterized.
"""

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from collections import deque

COOKIE_NAME = "staynest_session"
SESSION_SECONDS = 14 * 24 * 3600

_ALGORITHM = "pbkdf2_sha256"
_ITERATIONS = 200_000
_SALT_BYTES = 16
_MAX_ITERATIONS = 10_000_000

LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_ACCOUNT_LIMIT = 5
LOGIN_IP_LIMIT = 30

# key -> deque of monotonic timestamps of failed (or in-flight) login attempts
_login_failures: dict[str, deque] = {}
_login_lock = threading.Lock()
_SWEEP_THRESHOLD = 10_000
_MAX_KEY_EMAIL = 320


def hash_password(password: str) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 and a random 16-byte salt."""
    if not isinstance(password, str):
        raise TypeError("password must be a str")
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return f"{_ALGORITHM}${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Return True if password matches the stored hash. Never raises."""
    try:
        if not isinstance(password, str) or not isinstance(stored, str):
            return False
        parts = stored.split("$")
        if len(parts) != 4:
            return False
        algorithm, iterations_text, salt_hex, hash_hex = parts
        if algorithm != _ALGORITHM:
            return False
        if not iterations_text.isdigit():
            return False
        iterations = int(iterations_text)
        if iterations < 1 or iterations > _MAX_ITERATIONS:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        if not salt or not expected:
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, iterations, dklen=len(expected)
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(conn: sqlite3.Connection, user_id: int) -> str:
    """Create a new session for user_id and return the raw token."""
    conn.execute("DELETE FROM sessions WHERE expires_at <= datetime('now')")
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) "
        "VALUES (?, ?, datetime('now', '+14 days'))",
        (_token_hash(token), int(user_id)),
    )
    return token


def get_session_user(conn: sqlite3.Connection, token):
    """Return the user Row (id, email, name) for a valid session token, else None."""
    if not token or not isinstance(token, str):
        return None
    row = conn.execute(
        "SELECT users.id, users.email, users.name FROM sessions "
        "JOIN users ON users.id = sessions.user_id "
        "WHERE token_hash = ? AND expires_at > datetime('now')",
        (_token_hash(token),),
    ).fetchone()
    return row


def delete_session(conn: sqlite3.Connection, token) -> None:
    """Delete the session for the given raw token; no-op if token is falsy."""
    if not token or not isinstance(token, str):
        return
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


# ---------------------------------------------------------------------------
# login rate limiting (in-memory, per process, sliding window)
# ---------------------------------------------------------------------------

def _login_keys(ip: str, email: str) -> tuple[str, str]:
    return f"acct:{ip}|{email[:_MAX_KEY_EMAIL]}", f"ip:{ip}"


def _recent(key: str, now: float) -> deque:
    """Return the key's timestamps with entries older than the window dropped. Lock held."""
    q = _login_failures.get(key)
    if q is None:
        q = deque()
        _login_failures[key] = q
    cutoff = now - LOGIN_WINDOW_SECONDS
    while q and q[0] <= cutoff:
        q.popleft()
    return q


def _sweep(now: float) -> None:
    """Drop keys whose attempts have all expired. Lock held."""
    cutoff = now - LOGIN_WINDOW_SECONDS
    for key in [k for k, q in _login_failures.items() if not q or q[-1] <= cutoff]:
        del _login_failures[key]


def begin_login_attempt(ip: str, email: str):
    """Count a login attempt as failed up front; return its stamp, or None if blocked.

    The attempt is recorded under both the account key and the IP key before the
    password is checked, so concurrent requests cannot exceed the limits. Call
    login_succeeded() with the stamp when the password turns out to be correct.
    """
    acct_key, ip_key = _login_keys(ip, email)
    with _login_lock:
        now = time.monotonic()
        if len(_login_failures) > _SWEEP_THRESHOLD:
            _sweep(now)
        acct = _recent(acct_key, now)
        by_ip = _recent(ip_key, now)
        if len(acct) >= LOGIN_ACCOUNT_LIMIT or len(by_ip) >= LOGIN_IP_LIMIT:
            return None
        acct.append(now)
        by_ip.append(now)
        return now


def login_succeeded(ip: str, email: str, stamp: float) -> None:
    """Clear the account key and un-count this attempt from the IP key."""
    acct_key, ip_key = _login_keys(ip, email)
    with _login_lock:
        _login_failures.pop(acct_key, None)
        q = _login_failures.get(ip_key)
        if q is not None:
            try:
                q.remove(stamp)
            except ValueError:
                pass
            if not q:
                del _login_failures[ip_key]


def reset_login_limits() -> None:
    """Forget all recorded login attempts (for tests)."""
    with _login_lock:
        _login_failures.clear()
