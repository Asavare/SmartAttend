"""Local offline maintenance. Stop Flask and exit SQLite before restore."""

import argparse
import sqlite3
import os
from pathlib import Path
from contextlib import closing
from datetime import datetime
from database import DATABASE_PATH
from academic import backup_file


def verify(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if (
            db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("Invalid or inconsistent SQLite backup.")
        tables = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        required = {
            "classes",
            "subjects",
            "teachers",
            "students",
            "teacher_assignments",
            "attendance",
            "admin_users",
            "school_settings",
            "promotion_batches",
        }
        if not required <= tables:
            raise ValueError(
                "Restore requires a database backup with academic operations enabled."
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("path", nargs="?")
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm offline restore (replaces current database).",
    )
    args = parser.parse_args()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    if args.action == "backup":
        dest = (
            Path(args.path)
            if args.path
            else DATABASE_PATH.parent / f"smartattend_backup_{stamp}.db"
        )
        backup_file(dest)
        print("Backup saved:", dest)
        return
    if not args.confirm or not args.path:
        parser.error("Stop Flask and SQLite, then supply backup path and --confirm.")
    src = Path(args.path).resolve()
    if not src.is_file() or src == DATABASE_PATH.resolve():
        parser.error("Choose a different existing backup file.")
    for suffix in ("-wal", "-shm", "-journal"):
        if Path(str(DATABASE_PATH) + suffix).exists():
            parser.error(
                "SQLite sidecar files exist. Stop all database processes before restoring."
            )
    verify(src)
    rollback = DATABASE_PATH.parent / f"smartattend_before_restore_{stamp}.db"
    backup_file(rollback)
    tmp = DATABASE_PATH.parent / f".restore_{stamp}.db"
    try:
        with (
            closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(tmp)) as dest,
        ):
            source.backup(dest)
        with closing(sqlite3.connect(tmp)) as db, db:
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='web_sessions'"
            ).fetchone():
                db.execute("DELETE FROM web_sessions")
        verify(tmp)
        tmp.chmod(0o600)
        os.replace(tmp, DATABASE_PATH)
    finally:
        tmp.unlink(missing_ok=True)
    print("Database restored. Previous database retained:", rollback)


if __name__ == "__main__":
    main()
