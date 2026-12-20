"""Safe additive migration and shared academic-year helpers for SmartAttend."""

from contextlib import closing
from datetime import date
from pathlib import Path
from database import get_connection
import re
import sqlite3
import os

SCHEMA = """
CREATE TABLE IF NOT EXISTS school_settings (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS enrollment_history (
    student_id INTEGER NOT NULL REFERENCES students(student_id), academic_year TEXT NOT NULL,
    class_id INTEGER NOT NULL REFERENCES classes(class_id), roll_no INTEGER NOT NULL,
    was_active INTEGER NOT NULL CHECK(was_active IN(0,1)), recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(student_id,academic_year)
);
CREATE TABLE IF NOT EXISTS promotion_batches (
    batch_id INTEGER PRIMARY KEY, from_year TEXT NOT NULL UNIQUE, to_year TEXT NOT NULL UNIQUE,
    admin_id INTEGER NOT NULL REFERENCES admin_users(admin_id), promoted INTEGER NOT NULL,
    retained INTEGER NOT NULL, graduated INTEGER NOT NULL, copied_assignments INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS promotion_items (
    batch_id INTEGER NOT NULL REFERENCES promotion_batches(batch_id), student_id INTEGER NOT NULL REFERENCES students(student_id),
    from_class INTEGER NOT NULL REFERENCES classes(class_id), from_roll INTEGER NOT NULL,
    to_class INTEGER NOT NULL REFERENCES classes(class_id), to_roll INTEGER NOT NULL,
    action TEXT NOT NULL CHECK(action IN('promote','retain','graduate')), PRIMARY KEY(batch_id,student_id)
);
CREATE TABLE IF NOT EXISTS timetable_slots (
    slot_id INTEGER PRIMARY KEY AUTOINCREMENT, assignment_id INTEGER NOT NULL REFERENCES teacher_assignments(assignment_id),
    weekday INTEGER NOT NULL CHECK(weekday BETWEEN 0 AND 6), starts_at TEXT NOT NULL, ends_at TEXT NOT NULL,
    valid_from TEXT NOT NULL, valid_until TEXT, CHECK(starts_at < ends_at)
);
CREATE INDEX IF NOT EXISTS idx_p9_slots ON timetable_slots(assignment_id,weekday,valid_from,valid_until);
CREATE TABLE IF NOT EXISTS school_holidays (
    holiday_date TEXT PRIMARY KEY, title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS student_leave (
    leave_id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL REFERENCES students(student_id),
    academic_year TEXT NOT NULL, starts_on TEXT NOT NULL, ends_on TEXT NOT NULL, reason TEXT NOT NULL,
    approved_by INTEGER NOT NULL REFERENCES admin_users(admin_id), is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN(0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, CHECK(starts_on<=ends_on)
);
CREATE INDEX IF NOT EXISTS idx_p9_leave ON student_leave(student_id,academic_year,starts_on,ends_on);
CREATE TABLE IF NOT EXISTS teacher_notes (
    note_id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id INTEGER NOT NULL REFERENCES teachers(teacher_id),
    assignment_id INTEGER NOT NULL REFERENCES teacher_assignments(assignment_id),
    student_id INTEGER NOT NULL REFERENCES students(student_id), note TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS attendance_changes (
    change_id INTEGER PRIMARY KEY AUTOINCREMENT, assignment_id INTEGER NOT NULL REFERENCES teacher_assignments(assignment_id),
    student_id INTEGER NOT NULL REFERENCES students(student_id), attendance_date TEXT NOT NULL,
    old_status TEXT, new_status TEXT NOT NULL, actor_role TEXT NOT NULL, actor_id INTEGER NOT NULL,
    actor_name TEXT NOT NULL, action TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_p9_changes ON attendance_changes(changed_at);
CREATE TABLE IF NOT EXISTS correction_requests (
    request_id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id INTEGER NOT NULL REFERENCES teachers(teacher_id),
    assignment_id INTEGER NOT NULL REFERENCES teacher_assignments(assignment_id), attendance_date TEXT NOT NULL, reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN('Pending','Approved','Rejected')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reviewed_at TEXT,
    reviewed_by INTEGER REFERENCES admin_users(admin_id), review_note TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS p9_one_pending ON correction_requests(assignment_id,attendance_date) WHERE status='Pending';
CREATE TABLE IF NOT EXISTS correction_items (
    request_id INTEGER NOT NULL REFERENCES correction_requests(request_id),student_id INTEGER NOT NULL REFERENCES students(student_id),
    old_status TEXT,new_status TEXT NOT NULL CHECK(new_status IN('Present','Absent','Late','Excused')),
    PRIMARY KEY(request_id,student_id)
);
"""


def bounds(year):
    if not re.fullmatch(r"\d{4}-\d{4}", year):
        raise ValueError("Invalid academic year.")
    first, last = map(int, year.split("-"))
    if last != first + 1 or not 1900 <= first <= 9998:
        raise ValueError("Invalid academic year.")
    return date(first, 4, 1), date(last, 3, 31)


def current_year(db):
    row = db.execute(
        "SELECT value FROM school_settings WHERE key='current_year'"
    ).fetchone()
    if not row:
        raise RuntimeError("Academic schema is missing.")
    return row[0]


def setting(db, key, default):
    row = db.execute("SELECT value FROM school_settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def migrate():
    with closing(get_connection()) as db:
        cols = {r[1] for r in db.execute("PRAGMA table_info(teacher_assignments)")}
        if "is_active" not in cols:
            raise RuntimeError(
                "Complete the original assignment migration before installing this release."
            )
        rows = db.execute(
            "SELECT academic_year,COUNT(*) n FROM teacher_assignments WHERE is_active=1 GROUP BY academic_year ORDER BY academic_year DESC"
        ).fetchall()
        initial = next((r[0] for r in rows if valid_year(r[0])), None)
        if not initial:
            row = db.execute(
                "SELECT academic_year FROM teacher_assignments ORDER BY academic_year DESC LIMIT 1"
            ).fetchone()
            today = date.today()
            start = today.year if today.month >= 4 else today.year - 1
            initial = row[0] if row and valid_year(row[0]) else f"{start}-{start + 1}"
        db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
        try:
            db.execute(
                "INSERT OR IGNORE INTO school_settings VALUES ('current_year',?)",
                (initial,),
            )
            db.execute(
                "INSERT OR IGNORE INTO school_settings VALUES ('correction_days','2')"
            )
            db.execute(
                "INSERT OR IGNORE INTO school_settings VALUES ('shortage_threshold','75')"
            )
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError(
                    "Database contains foreign key errors; migration rolled back."
                )
            db.commit()
        except Exception:
            db.rollback()
            raise


def valid_year(year):
    try:
        bounds(year)
        return True
    except (ValueError, TypeError):
        return False


def backup_file(destination):
    """Create a new owner-only, consistent SQLite snapshot; never overwrite another file."""
    path = Path(destination)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    try:
        with (
            closing(get_connection()) as source,
            closing(sqlite3.connect(path)) as target,
        ):
            source.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Backup integrity check failed.")
        path.chmod(0o600)
        return path
    except Exception:
        path.unlink(missing_ok=True)
        raise


def report_roster(db, f, roster_classes, role, selected):
    """Use saved year-end snapshots for closed years; never invent prior enrollments."""
    if not roster_classes:
        return {}
    now = current_year(db)
    start, end = date.fromisoformat(f["start"]), date.fromisoformat(f["end"])
    selected_by_year = {}
    for a in selected:
        selected_by_year.setdefault(a["academic_year"], set()).add(a["class_id"])
    years = {now}
    if role == "admin":
        years.update(
            r[0]
            for r in db.execute("SELECT DISTINCT academic_year FROM enrollment_history")
        )
    output = {}
    for year in sorted(years):
        if f["year"] and year != f["year"]:
            continue
        if not valid_year(year):
            continue
        ys, ye = bounds(year)
        if (start > ye or end < ys) and role != "teacher":
            continue
        classes = (
            roster_classes
            if role == "admin" and not f["subject_id"]
            else selected_by_year.get(year, set())
        )
        if not classes:
            continue
        marks = ",".join("?" for _ in classes)
        fields = "st.student_id,st.full_name,st.admission_no,st.roll_no,st.is_active,st.class_id,c.grade,c.section"
        if year == now:
            sql = f"SELECT {fields} FROM students st JOIN classes c ON c.class_id=st.class_id WHERE st.is_active=1 AND st.class_id IN ({marks})"
            args = tuple(sorted(classes))
        elif role == "admin":
            sql = f"""SELECT {fields} FROM enrollment_history e JOIN students st ON st.student_id=e.student_id
                      JOIN classes c ON c.class_id=st.class_id
                      WHERE e.academic_year=? AND e.was_active=1 AND e.class_id IN ({marks})"""
            args = (year, *sorted(classes))
        else:
            continue
        for row in db.execute(sql, args):
            output[row["student_id"]] = dict(row)
    return output
