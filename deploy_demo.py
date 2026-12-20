"""Create a new fictional hosted school. Never reseed an existing database."""

from contextlib import closing, redirect_stdout
from getpass import getpass
import io
import os
import re
import secrets

from werkzeug.security import generate_password_hash
from database import DATABASE_PATH, get_connection, prepare_database
from security import valid_new_password
import seed

SECRET_FILE = DATABASE_PATH.parent / ".session-key"
DOMAIN_FILE = DATABASE_PATH.parent / ".deployment-domain"


def private_write(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(value + "\n")


def ask_password(label):
    password = getpass(f"New {label} password (12-128 characters): ")
    if not valid_new_password(password):
        raise SystemExit("Choose a strong, non-default password.")
    if password != getpass(f"Confirm {label} password: "):
        raise SystemExit("Passwords do not match.")
    return password


def main():
    if any(path.exists() for path in (DATABASE_PATH, SECRET_FILE, DOMAIN_FILE)):
        raise SystemExit(
            "Existing data or deployment settings found. Refusing to overwrite anything."
        )
    host = input("PythonAnywhere hostname (without https://): ").strip().lower()
    if not re.fullmatch(r"[a-z0-9-]+\.(?:eu\.)?pythonanywhere\.com", host):
        raise SystemExit("Enter the exact PythonAnywhere hostname, without https://.")
    admin = ask_password("admin")
    teacher = ask_password("teacher01")
    if admin == teacher:
        raise SystemExit("Choose different admin and teacher passwords.")

    os.environ["SMARTATTEND_SQLITE_JOURNAL"] = "DELETE"
    # A fresh, synthetic installation: hide the seed's local-only default-password messages.
    with redirect_stdout(io.StringIO()):
        seed.main()
    prepare_database()

    # Calculate every hash before opening the write transaction.
    with closing(get_connection()) as db:
        ids = db.execute("SELECT teacher_id,email FROM teachers").fetchall()
    password_rows = [
        (
            generate_password_hash(
                teacher
                if row["email"] == "teacher01@smartattend.demo"
                else secrets.token_urlsafe(32)
            ),
            row["teacher_id"],
        )
        for row in ids
    ]
    admin_hash = generate_password_hash(admin)
    with closing(get_connection()) as db, db:
        db.execute(
            "UPDATE admin_users SET password_hash=? WHERE username='admin'",
            (admin_hash,),
        )
        db.executemany(
            "UPDATE teachers SET password_hash=? WHERE teacher_id=?", password_rows
        )
        db.execute("DELETE FROM web_sessions")
        db.execute("DELETE FROM login_attempts")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Database integrity check failed.")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Database foreign key check failed.")

    # WSGI startup requires both files. A partial setup cannot expose the seed.
    private_write(SECRET_FILE, secrets.token_hex(32))
    private_write(DOMAIN_FILE, host)
    print("Fictional database created. All default passwords were replaced.")
    print("Admin username: admin")
    print("Teacher username: teacher01@smartattend.demo")
    print("Use only the private passwords entered above. No passwords were printed.")
    print(f"Configured site: https://{host}")


if __name__ == "__main__":
    main()
