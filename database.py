"""SQLite connection lifecycle and additive startup preparation."""

import os
import sqlite3
from pathlib import Path
from contextlib import closing

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "data" / "smartattend.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_assignments_active_teacher ON teacher_assignments(teacher_id,academic_year,is_active,class_id,subject_id)",
    "CREATE INDEX IF NOT EXISTS idx_students_active_class ON students(class_id,is_active,roll_no)",
    "CREATE INDEX IF NOT EXISTS idx_teachers_email_folded ON teachers(lower(email))",
    "CREATE INDEX IF NOT EXISTS idx_attendance_assignment_student_day ON attendance(assignment_id,student_id,attendance_date DESC)",
    "CREATE INDEX IF NOT EXISTS idx_enrollment_year_class ON enrollment_history(academic_year,class_id,was_active)",
    "CREATE INDEX IF NOT EXISTS idx_notes_owner_student ON teacher_notes(teacher_id,assignment_id,student_id,note_id)",
    "CREATE INDEX IF NOT EXISTS idx_corrections_teacher ON correction_requests(teacher_id,request_id)",
    "CREATE INDEX IF NOT EXISTS idx_changes_assignment_day ON attendance_changes(assignment_id,attendance_date)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_owner ON web_sessions(role,user_id)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_last_seen ON web_sessions(last_seen)",
    "CREATE INDEX IF NOT EXISTS idx_login_attempts_window ON login_attempts(window_start)",
)


def get_connection():
    """Each caller owns its connection and closes it with contextlib.closing."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    con = sqlite3.connect(DATABASE_PATH, timeout=10)
    if os.name == "posix":
        DATABASE_PATH.parent.chmod(0o700)
        DATABASE_PATH.chmod(0o600)
    con.execute("PRAGMA busy_timeout = 10000")
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def initialize_database():
    with closing(get_connection()) as con, con:
        con.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    print(f"Database ready: {DATABASE_PATH}")


def prepare_database():
    """Run once on application startup; existing records are never reseeded."""
    if not DATABASE_PATH.is_file():
        raise RuntimeError(
            "Database missing. Restore the existing database or run seed.py in a new sample project."
        )
    from security import ensure_security_tables

    with closing(get_connection()) as db, db:
        required = {
            "attendance",
            "teacher_assignments",
            "school_settings",
            "promotion_batches",
            "enrollment_history",
        }
        tables = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if not required <= tables:
            raise RuntimeError(
                "Existing database is missing the academic operations schema. Restore a compatible backup."
            )
        journal = os.getenv("SMARTATTEND_SQLITE_JOURNAL", "WAL").upper()
        statements = {
            "WAL": "PRAGMA journal_mode=WAL",
            "DELETE": "PRAGMA journal_mode=DELETE",
        }
        if journal not in statements:
            raise RuntimeError("SMARTATTEND_SQLITE_JOURNAL must be WAL or DELETE.")
        if db.execute(statements[journal]).fetchone()[0].upper() != journal:
            raise RuntimeError("Configured SQLite journal mode is unavailable.")
        ensure_security_tables(db)
        for statement in INDEXES:
            db.execute(statement)
        db.execute("PRAGMA optimize")


if __name__ == "__main__":
    initialize_database()
