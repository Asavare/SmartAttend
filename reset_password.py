"""Offline password recovery. Run only as a trusted local school administrator."""

import argparse
from contextlib import closing
from getpass import getpass
from werkzeug.security import generate_password_hash
from database import DATABASE_PATH, get_connection
from security import ensure_security_tables, valid_new_password


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["admin", "teacher"])
    parser.add_argument("identity", help="Administrator username or teacher email")
    args = parser.parse_args()
    if not DATABASE_PATH.is_file():
        parser.error("Existing school database not found.")
    password = getpass("New password: ")
    if not valid_new_password(password) or password != getpass("Confirm password: "):
        parser.error("Passwords must match and be non-default, 12–128 characters.")
    new_hash = generate_password_hash(password)
    with closing(get_connection()) as db, db:
        ensure_security_tables(db)
        if args.role == "admin":
            row = db.execute(
                "SELECT admin_id FROM admin_users WHERE username=?", (args.identity,)
            ).fetchone()
            sql = "UPDATE admin_users SET password_hash=? WHERE admin_id=?"
        else:
            row = db.execute(
                "SELECT teacher_id FROM teachers WHERE lower(email)=lower(?)",
                (args.identity,),
            ).fetchone()
            sql = "UPDATE teachers SET password_hash=? WHERE teacher_id=?"
        if not row:
            parser.error("Account not found.")
        db.execute(sql, (new_hash, row[0]))
        db.execute(
            "DELETE FROM web_sessions WHERE role=? AND user_id=?", (args.role, row[0])
        )
    print("Password updated. All existing sessions for this account have ended.")


if __name__ == "__main__":
    main()
