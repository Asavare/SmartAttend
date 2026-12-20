"""Attendance, timetable and student alert business logic."""

import hashlib
import json
from datetime import date, datetime, timedelta
from flask import abort, session
from academic import bounds, current_year, setting
from services.reporting import summarize

STATUSES = ("Present", "Absent", "Late", "Excused")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def assignment_rows(db, teacher_id=None):
    sql = """SELECT ta.*,c.grade,c.section,s.subject_name,t.full_name teacher_name FROM teacher_assignments ta
           JOIN classes c USING(class_id) JOIN subjects s USING(subject_id) JOIN teachers t USING(teacher_id)
           WHERE ta.is_active=1 AND t.is_active=1 AND ta.academic_year=?"""
    args = [current_year(db)]
    if teacher_id is not None:
        sql += " AND ta.teacher_id=?"
        args.append(teacher_id)
    return db.execute(
        sql + " ORDER BY c.grade,c.section,s.subject_name", args
    ).fetchall()


def owned_assignment(db, aid, teacher_id):
    a = db.execute(
        """SELECT ta.*,c.grade,c.section,s.subject_name,t.full_name teacher_name FROM teacher_assignments ta
       JOIN classes c USING(class_id) JOIN subjects s USING(subject_id) JOIN teachers t USING(teacher_id)
       WHERE ta.assignment_id=? AND ta.teacher_id=? AND ta.is_active=1 AND t.is_active=1 AND ta.academic_year=?""",
        (aid, teacher_id, current_year(db)),
    ).fetchone()
    if not a:
        abort(403)
    return a


def active_roster(db, a, day):
    return db.execute(
        """SELECT st.student_id,st.full_name,st.admission_no,st.roll_no,x.status,
       EXISTS(SELECT 1 FROM student_leave l WHERE l.student_id=st.student_id AND l.academic_year=?
           AND l.is_active=1 AND ? BETWEEN l.starts_on AND l.ends_on) AS approved_leave
       FROM students st LEFT JOIN attendance x ON x.student_id=st.student_id AND x.assignment_id=? AND x.attendance_date=?
       WHERE st.class_id=? AND st.is_active=1 ORDER BY st.roll_no""",
        (a["academic_year"], day, a["assignment_id"], day, a["class_id"]),
    ).fetchall()


def previous_assignment_record(db, a, day):
    return db.execute(
        """SELECT 1 FROM attendance x JOIN teacher_assignments ta USING(assignment_id)
      WHERE ta.class_id=? AND ta.subject_id=? AND ta.academic_year=? AND x.attendance_date=?
      AND ta.assignment_id<>? LIMIT 1""",
        (a["class_id"], a["subject_id"], a["academic_year"], day, a["assignment_id"]),
    ).fetchone()


def write_changes(db, aid, day, changes, action):
    # Changes are computed from server-side records under BEGIN IMMEDIATE.
    db.executemany(
        """INSERT INTO attendance(student_id,assignment_id,attendance_date,status) VALUES(?,?,?,?)
       ON CONFLICT(student_id,assignment_id,attendance_date) DO UPDATE SET status=excluded.status,marked_at=CURRENT_TIMESTAMP
       WHERE attendance.status<>excluded.status""",
        [(sid, aid, day, new) for sid, old, new in changes],
    )
    actor = (
        session["role"],
        session["user_id"],
        session.get("full_name", "User"),
        action,
    )
    db.executemany(
        """INSERT INTO attendance_changes(assignment_id,student_id,attendance_date,old_status,new_status,actor_role,actor_id,actor_name,action)
       VALUES(?,?,?,?,?,?,?,?,?)""",
        [(aid, sid, day, old, new, *actor) for sid, old, new in changes],
    )


def daily_schedule(db, teacher_id, day):
    year = current_year(db)
    ys, ye = bounds(year)
    if not ys <= day <= ye:
        return [], None
    holiday = db.execute(
        "SELECT title FROM school_holidays WHERE holiday_date=?", (day.isoformat(),)
    ).fetchone()
    if holiday:
        return [], holiday[0]
    slots = db.execute(
        """SELECT slot.*,ta.assignment_id,ta.class_id,ta.subject_id,c.grade,c.section,s.subject_name,
        (SELECT COUNT(*) FROM students st WHERE st.class_id=ta.class_id AND st.is_active=1) AS roster_total,
        (SELECT COUNT(*) FROM attendance x JOIN students st USING(student_id)
          WHERE x.assignment_id=ta.assignment_id AND x.attendance_date=? AND st.is_active=1 AND st.class_id=ta.class_id) AS roster_marked,
        EXISTS(SELECT 1 FROM attendance x JOIN teacher_assignments old USING(assignment_id)
          WHERE old.class_id=ta.class_id AND old.subject_id=ta.subject_id AND old.academic_year=ta.academic_year
          AND old.assignment_id<>ta.assignment_id AND x.attendance_date=?) AS previous_recorded
        FROM timetable_slots slot
      JOIN teacher_assignments ta USING(assignment_id) JOIN teachers t USING(teacher_id) JOIN classes c USING(class_id)
      JOIN subjects s USING(subject_id)
      WHERE ta.teacher_id=? AND ta.is_active=1 AND t.is_active=1 AND ta.academic_year=? AND slot.weekday=?
       AND slot.valid_from<=? AND (slot.valid_until IS NULL OR slot.valid_until>=?)
      ORDER BY slot.starts_at""",
        (
            day.isoformat(),
            day.isoformat(),
            teacher_id,
            year,
            day.weekday(),
            day.isoformat(),
            day.isoformat(),
        ),
    ).fetchall()
    out = []
    now = datetime.now()
    for r in slots:
        item = dict(r)
        n = r["roster_total"]
        marked = r["roster_marked"]
        if not n:
            status = "No active students"
        elif marked == n:
            status = "Completed"
        elif r["previous_recorded"]:
            status = "Recorded by previous assignment"
        elif day < now.date() or (
            day == now.date() and now.strftime("%H:%M") >= r["ends_at"]
        ):
            status = "Overdue" if day < now.date() else "Pending"
        elif day > now.date() or now.strftime("%H:%M") < r["starts_at"]:
            status = "Upcoming"
        else:
            status = "In progress"
        item.update(total=n, marked=marked, status=status, day=day.isoformat())
        out.append(item)
    return out, None


def teacher_reminders(db, teacher_id, today_items=None):
    result = []
    for offset in range(7):
        if offset == 0 and today_items is not None:
            items = today_items
        else:
            items, _ = daily_schedule(
                db, teacher_id, date.today() - timedelta(days=offset)
            )
        result.extend(i for i in items if i["status"] in ("Pending", "Overdue"))
    return result


def teacher_student_items(db, teacher_id):
    year = current_year(db)
    threshold = int(setting(db, "shortage_threshold", "75"))
    rows = db.execute(
        """SELECT ta.assignment_id,st.student_id,st.full_name,st.admission_no,st.roll_no,c.grade,c.section,s.subject_name
      FROM teacher_assignments ta JOIN students st ON st.class_id=ta.class_id AND st.is_active=1
      JOIN classes c ON c.class_id=ta.class_id JOIN subjects s USING(subject_id) JOIN teachers t USING(teacher_id)
      WHERE ta.teacher_id=? AND ta.is_active=1 AND t.is_active=1 AND ta.academic_year=?
      ORDER BY c.grade,c.section,s.subject_name,st.roll_no""",
        (teacher_id, year),
    )
    items = {(r["assignment_id"], r["student_id"]): dict(r, records=[]) for r in rows}
    records = db.execute(
        """SELECT x.assignment_id,x.student_id,x.status,x.attendance_date
      FROM attendance x JOIN teacher_assignments ta USING(assignment_id) JOIN teachers t USING(teacher_id)
      JOIN students st ON st.student_id=x.student_id
      WHERE ta.teacher_id=? AND ta.is_active=1 AND t.is_active=1 AND ta.academic_year=?
      AND st.is_active=1 AND st.class_id=ta.class_id ORDER BY x.attendance_date DESC""",
        (teacher_id, year),
    )
    for r in records:
        key = (r["assignment_id"], r["student_id"])
        if key in items:
            items[key]["records"].append(dict(r))
    for item in items.values():
        rec = item["records"]
        m = summarize(rec)
        streak = 0
        for r in rec:
            if r["status"] == "Excused":
                continue
            if r["status"] != "Absent":
                break
            streak += 1
        late = sum(r["status"] == "Late" for r in rec[:10])
        flags = []
        if streak >= 3:
            flags.append(f"{streak} consecutive recorded absences")
        if m["rate"] is not None and m["rate"] < threshold:
            flags.append(f"Below {threshold}%")
        if late >= 3:
            flags.append(f"{late} late in last {min(10, len(rec))} records")
        item.update(metrics=m, flags=flags, threshold=threshold)
    return list(items.values())


def add_slot(db, aid, weekday, starts, ends, effective):
    year = current_year(db)
    ys, ye = bounds(year)
    a = db.execute(
        """SELECT ta.* FROM teacher_assignments ta JOIN teachers t USING(teacher_id)
      WHERE ta.assignment_id=? AND ta.academic_year=? AND ta.is_active=1 AND t.is_active=1""",
        (aid, year),
    ).fetchone()
    if not a:
        raise ValueError("Select an active current-year assignment.")
    try:
        for val in (starts, ends):
            if (
                len(val) != 5
                or datetime.strptime(val, "%H:%M").strftime("%H:%M") != val
            ):
                raise ValueError
    except ValueError:
        raise ValueError("Enter valid 24-hour start and end times.")
    if not 0 <= weekday <= 6 or starts >= ends or not ys <= effective <= ye:
        raise ValueError("Invalid weekday, time or effective date.")
    conflict = db.execute(
        """SELECT 1 FROM timetable_slots sl JOIN teacher_assignments ta USING(assignment_id)
      WHERE ta.is_active=1 AND ta.academic_year=? AND sl.weekday=? AND (sl.valid_until IS NULL OR sl.valid_until>=?)
      AND (ta.assignment_id=? OR ((ta.teacher_id=? OR ta.class_id=?) AND sl.starts_at<? AND sl.ends_at>?)) LIMIT 1""",
        (
            year,
            weekday,
            effective.isoformat(),
            aid,
            a["teacher_id"],
            a["class_id"],
            ends,
            starts,
        ),
    ).fetchone()
    if conflict:
        raise ValueError(
            "Conflict: this subject already has a slot that day, or the teacher/class is busy."
        )
    db.execute(
        "INSERT INTO timetable_slots(assignment_id,weekday,starts_at,ends_at,valid_from) VALUES(?,?,?,?,?)",
        (aid, weekday, starts, ends, effective.isoformat()),
    )


def register_version(db, assignment_id, day, roster):
    """Version is an optimistic concurrency guard, not an authorization token."""
    revision = db.execute(
        "SELECT COALESCE(MAX(change_id),0) FROM attendance_changes WHERE assignment_id=? AND attendance_date=?",
        (assignment_id, day),
    ).fetchone()[0]
    values = [
        [row["student_id"], row["status"], row["approved_leave"]] for row in roster
    ]
    return hashlib.sha256(
        json.dumps(
            [assignment_id, day, revision, values], separators=(",", ":")
        ).encode()
    ).hexdigest()
