"""Application authentication, request security, and local configuration."""

import hashlib
from functools import wraps
from hashlib import pbkdf2_hmac
from hmac import compare_digest
from werkzeug.security import check_password_hash
import hmac
import os
import secrets
import time
from contextlib import closing
from datetime import timedelta

from flask import abort, flash, redirect, request, session, url_for
from database import DATABASE_PATH, get_connection

IDLE_SECONDS = 30 * 60
ABSOLUTE_SECONDS = 8 * 60 * 60
WINDOW_SECONDS = 15 * 60
SESSION_TOUCH_SECONDS = 30
DEFAULT_PASSWORDS = {"Teacher@123", "Admin@123"}


def secret_key():
    supplied = os.getenv("SMARTATTEND_SECRET_KEY")
    if supplied:
        if len(supplied) < 32 or len(set(supplied)) < 12:
            raise RuntimeError(
                "SMARTATTEND_SECRET_KEY must have at least 32 characters."
            )
        return supplied
    if os.getenv("SMARTATTEND_HTTPS") == "1":
        raise RuntimeError("Set SMARTATTEND_SECRET_KEY for HTTPS deployment.")
    path = DATABASE_PATH.parent / ".session-key"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w") as file:
            file.write(secrets.token_hex(32))
    path.chmod(0o600)
    key = path.read_text().strip()
    if len(key) < 32:
        raise RuntimeError(
            "Invalid session key. Stop the server and regenerate the local key."
        )
    return key


def csrf_token():
    return session.setdefault("csrf_token", secrets.token_urlsafe(32))


def ensure_security_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS login_attempts (
        rate_key TEXT PRIMARY KEY, attempts INTEGER NOT NULL, window_start INTEGER NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS web_sessions (
        token_hash TEXT PRIMARY KEY, role TEXT NOT NULL, user_id INTEGER NOT NULL,
        credential_hash TEXT NOT NULL, created_at INTEGER NOT NULL, last_seen INTEGER NOT NULL
    )""")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def account(db, role, user_id):
    if role == "teacher":
        return db.execute(
            "SELECT full_name,password_hash FROM teachers WHERE teacher_id=? AND is_active=1",
            (user_id,),
        ).fetchone()
    if role == "admin":
        return db.execute(
            "SELECT full_name,password_hash FROM admin_users WHERE admin_id=? AND is_active=1",
            (user_id,),
        ).fetchone()
    return None


def replace_password(db, role, user_id, expected_hash, new_hash):
    """Compare-and-swap the verified credential using fixed SQL per role."""
    if role == "admin":
        sql = "UPDATE admin_users SET password_hash=? WHERE admin_id=? AND is_active=1 AND password_hash=?"
    elif role == "teacher":
        sql = "UPDATE teachers SET password_hash=? WHERE teacher_id=? AND is_active=1 AND password_hash=?"
    else:
        abort(403)
    return db.execute(sql, (new_hash, user_id, expected_hash)).rowcount


def start_session(
    role, user_id, verified_hash, *, upgraded_hash=None, initial_password=False
):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with closing(get_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = account(db, role, user_id)
        if not row or not hmac.compare_digest(row["password_hash"], verified_hash):
            abort(409)
        if upgraded_hash:
            replace_password(db, role, user_id, verified_hash, upgraded_hash)
            db.execute(
                "DELETE FROM web_sessions WHERE role=? AND user_id=?", (role, user_id)
            )
        old = session.get("auth_token")
        if isinstance(old, str):
            db.execute("DELETE FROM web_sessions WHERE token_hash=?", (digest(old),))
        db.execute(
            "DELETE FROM web_sessions WHERE last_seen<? OR created_at<?",
            (now - IDLE_SECONDS, now - ABSOLUTE_SECONDS),
        )
        db.execute(
            "INSERT INTO web_sessions VALUES(?,?,?,?,?,?)",
            (
                digest(token),
                role,
                user_id,
                digest(upgraded_hash or verified_hash),
                now,
                now,
            ),
        )
    session.clear()
    session.permanent = True
    session.update(
        user_id=user_id,
        role=role,
        full_name=row["full_name"],
        auth_token=token,
        initial_password=initial_password,
    )


def end_session():
    token = session.get("auth_token")
    if isinstance(token, str):
        with closing(get_connection()) as db, db:
            db.execute("DELETE FROM web_sessions WHERE token_hash=?", (digest(token),))
    session.clear()


def validate_session():
    token = session.get("auth_token")
    if "user_id" not in session:
        return
    role, uid = session.get("role"), session.get("user_id")
    if (
        not isinstance(token, str)
        or role not in ("admin", "teacher")
        or not isinstance(uid, int)
    ):
        session.clear()
        return
    now = int(time.time())
    valid = False
    with closing(get_connection()) as db, db:
        row = db.execute(
            "SELECT * FROM web_sessions WHERE token_hash=?", (digest(token),)
        ).fetchone()
        user = account(db, role, uid)
        if (
            row
            and user
            and row["role"] == role
            and row["user_id"] == uid
            and 0 <= now - row["last_seen"] <= IDLE_SECONDS
            and 0 <= now - row["created_at"] <= ABSOLUTE_SECONDS
            and hmac.compare_digest(
                row["credential_hash"], digest(user["password_hash"])
            )
        ):
            valid = True
            if now - row["last_seen"] >= SESSION_TOUCH_SECONDS:
                db.execute(
                    "UPDATE web_sessions SET last_seen=? WHERE token_hash=? AND last_seen<?",
                    (now, digest(token), now),
                )
            if session.get("full_name") != user["full_name"]:
                session["full_name"] = user["full_name"]
        else:
            db.execute("DELETE FROM web_sessions WHERE token_hash=?", (digest(token),))
    if not valid:
        session.clear()
        flash("Your session ended. Please sign in again.", "warning")


def rate_limit(scope, identity):
    """Reserve one attempt before checking a password; persists across restarts."""
    address = request.remote_addr or "unknown"
    keys = [
        (digest(f"{scope}:account:{identity.casefold()}"), 8),
        (digest(f"{scope}:ip:{address}"), 100),
    ]
    now = int(time.time())
    with closing(get_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "DELETE FROM login_attempts WHERE window_start<=?", (now - WINDOW_SECONDS,)
        )
        for key, limit in keys:
            row = db.execute(
                "SELECT attempts FROM login_attempts WHERE rate_key=?", (key,)
            ).fetchone()
            if row and row[0] >= limit:
                abort(429)
        for key, _ in keys:
            db.execute(
                """INSERT INTO login_attempts VALUES(?,1,?)
                ON CONFLICT(rate_key) DO UPDATE SET attempts=attempts+1""",
                (key, now),
            )
    return keys[0][0]


def clear_account_limit(key):
    with closing(get_connection()) as db, db:
        db.execute("DELETE FROM login_attempts WHERE rate_key=?", (key,))


def valid_new_password(value):
    return 12 <= len(value) <= 128 and value.casefold() not in {
        "teacher@123",
        "admin@123",
        "password1234",
        "123456789012",
        "passwordpassword",
    }


def configure_security(app):
    https = os.getenv("SMARTATTEND_HTTPS") == "1"
    hosts = os.getenv("SMARTATTEND_TRUSTED_HOSTS", "localhost,127.0.0.1,[::1]")
    if https and not os.getenv("SMARTATTEND_TRUSTED_HOSTS"):
        raise RuntimeError("Set SMARTATTEND_TRUSTED_HOSTS before HTTPS deployment.")
    app.config.update(
        SECRET_KEY=secret_key(),
        DEBUG=False,
        TESTING=False,
        SMARTATTEND_HTTPS=https,
        SESSION_COOKIE_NAME="__Host-smartattend_session"
        if https
        else "smartattend_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_DOMAIN=None,
        SESSION_COOKIE_PATH="/",
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=https,
        PERMANENT_SESSION_LIFETIME=timedelta(seconds=IDLE_SECONDS),
        SESSION_REFRESH_EACH_REQUEST=True,
        TRUSTED_HOSTS=[h.strip() for h in hosts.split(",") if h.strip()],
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=512 * 1024,
        MAX_FORM_PARTS=2500,
    )

    @app.context_processor
    def security_context():
        return {"csrf_token": csrf_token}

    @app.before_request
    def secure_request():
        if https and not request.is_secure:
            abort(400)
        if any(
            isinstance(value, int) and not 1 <= value <= 2**63 - 1
            for value in (request.view_args or {}).values()
        ):
            abort(400)
        if request.endpoint == "static":
            return
        validate_session()
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.headers.get("Sec-Fetch-Site") == "cross-site":
                abort(403)
            supplied = request.form.get("csrf_token", "")
            stored = session.get("csrf_token")
            if (
                not isinstance(stored, str)
                or not supplied
                or not hmac.compare_digest(stored.encode(), supplied.encode())
            ):
                abort(403, "The form has expired. Reload the page and try again.")
        if https and session.get("initial_password"):
            end_session()
            flash(
                "Ask your administrator to replace the initial password before signing in.",
                "warning",
            )
            return redirect(url_for("auth.login"))

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        if https:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store, private"
        if response.status_code in (403, 429):
            app.logger.warning(
                "Security rejection: status=%s endpoint=%s role=%s",
                response.status_code,
                request.endpoint or "unknown",
                session.get("role", "anonymous"),
            )
        if response.status_code == 429:
            response.headers["Retry-After"] = str(WINDOW_SECONDS)
        return response


def login_required(role=None):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to continue.", "warning")
                return redirect(url_for("auth.login", role=role or "teacher"))
            if session.get("role") not in ("teacher", "admin") or (
                role and session.get("role") != role
            ):
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def verify_password(password, stored_hash):
    try:
        if stored_hash.startswith("pbkdf2_sha256$"):
            _, rounds, salt, expected = stored_hash.split("$")
            rounds = int(rounds)
            if not 100_000 <= rounds <= 2_000_000:
                return False
            return compare_digest(
                pbkdf2_hmac(
                    "sha256", password.encode(), bytes.fromhex(salt), rounds
                ).hex(),
                expected,
            )
        return check_password_hash(stored_hash, password)
    except (ValueError, TypeError, AttributeError):
        return False
