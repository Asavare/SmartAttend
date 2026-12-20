"""HTTP routes for auth."""

from contextlib import closing
from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from database import get_connection
from security import login_required, account, replace_password
import os
from flask import current_app
from werkzeug.security import generate_password_hash
from security import (
    start_session,
    end_session,
    rate_limit,
    clear_account_limit,
    valid_new_password,
    DEFAULT_PASSWORDS,
    verify_password,
)

DUMMY_HASH = generate_password_hash(os.urandom(32).hex())

bp = Blueprint("auth", __name__)


@bp.route("/", methods=["GET"])
def home():
    if session.get("role") == "admin":
        return redirect(url_for("admin.dashboard"))
    if session.get("role") == "teacher":
        return redirect(url_for("teacher.dashboard"))
    return redirect(url_for("auth.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    selected_role = request.args.get("role", "teacher").lower()
    if selected_role not in ("admin", "teacher"):
        selected_role = "teacher"

    if request.method == "POST":
        selected_role = request.form.get("role", "teacher").lower()
        identity = request.form.get("identity", "").strip()
        password = request.form.get("password", "")

        if (
            selected_role not in ("admin", "teacher")
            or not identity
            or not password
            or len(identity) > 254
            or len(password) > 128
        ):
            flash("Enter your login details and select a valid account type.", "danger")
            return render_template("login.html", selected_role=selected_role)

        account_limit = rate_limit("login", selected_role + ":" + identity)
        with closing(get_connection()) as con, con:
            if selected_role == "admin":
                user = con.execute(
                    """
                    SELECT admin_id AS id, username AS identity, full_name, password_hash
                    FROM admin_users
                    WHERE username = ? AND is_active = 1
                """,
                    (identity,),
                ).fetchone()
            else:
                user = con.execute(
                    """
                    SELECT teacher_id AS id, email AS identity, full_name, password_hash
                    FROM teachers
                    WHERE lower(email) = lower(?) AND is_active = 1
                """,
                    (identity,),
                ).fetchone()

        authenticated = verify_password(
            password, user["password_hash"] if user else DUMMY_HASH
        )
        initial = password in DEFAULT_PASSWORDS
        if (
            user
            and authenticated
            and not (initial and current_app.config["SMARTATTEND_HTTPS"])
        ):
            upgraded = (
                generate_password_hash(password)
                if user["password_hash"].startswith("pbkdf2_sha256$")
                else None
            )
            start_session(
                selected_role,
                user["id"],
                user["password_hash"],
                upgraded_hash=upgraded,
                initial_password=initial,
            )
            clear_account_limit(account_limit)
            current_app.logger.info(
                "Authentication success: role=%s user_id=%s", selected_role, user["id"]
            )
            if password in DEFAULT_PASSWORDS:
                flash(
                    "Your account uses a shared initial password. Change it before using real school records.",
                    "warning",
                )
            flash(f"Welcome, {user['full_name']}!", "success")
            return redirect(
                url_for(
                    "admin.dashboard"
                    if selected_role == "admin"
                    else "teacher.dashboard"
                )
            )

        current_app.logger.warning("Authentication failed: role=%s", selected_role)
        flash("Invalid username/email or password.", "danger")

    return render_template("login.html", selected_role=selected_role)


@bp.route("/logout", methods=["POST"])
def logout():
    end_session()
    flash("You have been logged out.", "success")
    return redirect(url_for("auth.login"))


@bp.route("/account/password", methods=["GET", "POST"])
@login_required(None)
def change_password():
    if request.method == "POST":
        old = request.form.get("old", "")
        new = request.form.get("new", "")
        if (
            not valid_new_password(new)
            or len(old) > 128
            or new != request.form.get("confirm")
            or new == old
        ):
            flash(
                "Use a different, non-default password of 12–128 characters and confirm it.",
                "danger",
            )
            return redirect(url_for("auth.change_password"))
        limit_key = rate_limit("password", f"{session['role']}:{session['user_id']}")
        role = session["role"]
        uid = session["user_id"]
        with closing(get_connection()) as db:
            row = account(db, role, uid)
        if not row or not verify_password(old, row["password_hash"]):
            flash("Current password is incorrect.", "danger")
            return redirect(url_for("auth.change_password"))
        new_hash = generate_password_hash(new)
        with closing(get_connection()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            changed = replace_password(db, role, uid, row["password_hash"], new_hash)
            if not changed:
                abort(409)
            db.execute(
                "DELETE FROM web_sessions WHERE role=? AND user_id=?", (role, uid)
            )
        current_app.logger.info("Password changed: role=%s user_id=%s", role, uid)
        clear_account_limit(limit_key)
        end_session()
        flash("Password changed. Sign in again.", "success")
        return redirect(url_for("auth.login", role=role))
    return render_template("school_password.html")
