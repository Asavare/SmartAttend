"""Read-only attendance analytics and student history for SmartAttend."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from flask import abort, request, session
from academic import current_year, report_roster

STATUSES = ("Present", "Absent", "Late", "Excused")
COLORS = ("#15866c", "#d64f58", "#d99b26", "#7390b8")


def summarize(rows):
    counts = Counter(r["status"] for r in rows)
    attended = counts["Present"] + counts["Late"]
    eligible = attended + counts["Absent"]
    return dict(
        counts={s: counts[s] for s in STATUSES},
        total=sum(counts.values()),
        eligible=eligible,
        attended=attended,
        rate=100 * attended / eligible if eligible else None,
    )


def filters():
    today = date.today()
    preset = request.args.get("period", "monthly")
    if preset not in ("daily", "weekly", "monthly", "custom"):
        abort(400, "Invalid period.")
    defaults = {
        "daily": today,
        "weekly": today - timedelta(days=6),
        "monthly": today.replace(day=1),
        "custom": today.replace(day=1),
    }
    try:
        # Explicit dates take priority, enabling stable history links.
        start = date.fromisoformat(
            request.args.get("start") or defaults[preset].isoformat()
        )
        end = date.fromisoformat(request.args.get("end") or today.isoformat())
        threshold = int(request.args.get("threshold", "75"))
        class_id = int(request.args.get("class_id") or 0)
        subject_id = int(request.args.get("subject_id") or 0)
    except ValueError:
        abort(400, "Invalid report filter.")
    if start > end or end > today or (end - start).days > 365:
        abort(400, "Choose an ordered, non-future date range of at most 366 days.")
    if not 0 <= threshold <= 100 or min(class_id, subject_id) < 0:
        abort(400, "Invalid threshold or filter.")
    return dict(
        start=start.isoformat(),
        end=end.isoformat(),
        period=preset,
        class_id=class_id,
        subject_id=subject_id,
        year=request.args.get("year", ""),
        threshold=threshold,
        q=request.args.get("q", "").strip()[:100],
        shortage=request.args.get("shortage") == "1",
        today=today.isoformat(),
    )


def report_data(db, f, student_id=None, max_records=150_000):
    # Recheck the account on EVERY request, including existing sessions.
    role = session.get("role")
    if role == "teacher":
        active = db.execute(
            "SELECT 1 FROM teachers WHERE teacher_id=? AND is_active=1",
            (session["user_id"],),
        ).fetchone()
        restriction = "WHERE ta.teacher_id=? AND ta.is_active=1 AND ta.academic_year=?"
        params = (session["user_id"], current_year(db))
    elif role == "admin":
        active = db.execute(
            "SELECT 1 FROM admin_users WHERE admin_id=? AND is_active=1",
            (session["user_id"],),
        ).fetchone()
        restriction, params = "", ()
    else:
        abort(403)
    if not active:
        abort(403)

    assignments = db.execute(
        """
        SELECT ta.*, c.grade, c.section, s.subject_name
        FROM teacher_assignments ta
        JOIN classes c ON c.class_id=ta.class_id
        JOIN subjects s ON s.subject_id=ta.subject_id
        """
        + restriction
        + " ORDER BY c.grade,c.section,s.subject_name",
        params,
    ).fetchall()
    if role == "admin":
        classes = db.execute("SELECT * FROM classes ORDER BY grade,section").fetchall()
        subjects = db.execute("SELECT * FROM subjects ORDER BY subject_name").fetchall()
    else:
        class_map = {a["class_id"]: a for a in assignments}
        subject_map = {a["subject_id"]: a for a in assignments}
        classes = sorted(class_map.values(), key=lambda a: (a["grade"], a["section"]))
        subjects = sorted(subject_map.values(), key=lambda a: a["subject_name"])
    years = sorted({a["academic_year"] for a in assignments}, reverse=True)
    if (
        (f["class_id"] and f["class_id"] not in {c["class_id"] for c in classes})
        or (
            f["subject_id"]
            and f["subject_id"] not in {s["subject_id"] for s in subjects}
        )
        or (f["year"] and f["year"] not in years)
    ):
        abort(403 if role == "teacher" else 400, "Filter not available.")
    selected = [
        a
        for a in assignments
        if (not f["class_id"] or a["class_id"] == f["class_id"])
        and (not f["subject_id"] or a["subject_id"] == f["subject_id"])
        and (not f["year"] or a["academic_year"] == f["year"])
    ]
    # For teachers the EXACT active class/subject/year combination must be allowed.
    if (
        role == "teacher"
        and any(f[k] for k in ("class_id", "subject_id", "year"))
        and not selected
    ):
        abort(403)

    roster_classes = {a["class_id"] for a in selected}
    if role == "admin" and not f["subject_id"] and not f["year"]:
        roster_classes = {
            c["class_id"]
            for c in classes
            if not f["class_id"] or c["class_id"] == f["class_id"]
        }
    # Historical enrollment roster
    students = report_roster(db, f, roster_classes, role, selected)

    records = []
    if selected:
        # Use database authorization again in SQL instead of trusting browser parameters.
        # IDs in the IN list were derived on the server, not submitted by the client.
        ids = [a["assignment_id"] for a in selected]
        placeholders = ",".join("?" for _ in ids)
        sql = f"""
            SELECT x.student_id,x.status,x.attendance_date,x.assignment_id,
                   ta.class_id AS recorded_class_id, ta.academic_year, sub.subject_name,
                   c.grade AS recorded_grade,c.section AS recorded_section,t.full_name AS teacher_name,
                   st.full_name,st.admission_no,st.roll_no,st.is_active,st.class_id,
                   current_class.grade,current_class.section
            FROM attendance x
            JOIN teacher_assignments ta ON ta.assignment_id=x.assignment_id
            JOIN students st ON st.student_id=x.student_id
            JOIN classes c ON c.class_id=ta.class_id
            JOIN classes current_class ON current_class.class_id=st.class_id
            JOIN subjects sub ON sub.subject_id=ta.subject_id
            JOIN teachers t ON t.teacher_id=ta.teacher_id
            WHERE x.assignment_id IN ({placeholders})
              AND x.attendance_date BETWEEN ? AND ?
        """
        args = ids + [f["start"], f["end"]]
        if role == "teacher":
            sql += " AND ta.teacher_id=? AND ta.is_active=1 AND t.is_active=1 AND st.is_active=1 AND st.class_id=ta.class_id"
            args.append(session["user_id"])
        if student_id is not None:
            sql += " AND st.student_id=?"
            args.append(student_id)
        sql += " ORDER BY x.attendance_date DESC,c.grade,c.section,sub.subject_name,st.roll_no"
        sql += " LIMIT ?"
        args.append(max_records + 1)
        for row in db.execute(sql, args):
            if len(records) >= max_records:
                abort(413, "Narrow the report date range or class filters.")
            r = dict(row)
            records.append(r)
            # Historical admin records can include students who moved or left school.
            if r["student_id"] not in students:
                students[r["student_id"]] = {
                    k: r[k]
                    for k in (
                        "student_id",
                        "full_name",
                        "admission_no",
                        "roll_no",
                        "is_active",
                        "class_id",
                        "grade",
                        "section",
                    )
                }

    if student_id is not None:
        if student_id not in students:
            abort(403 if role == "teacher" else 404)
        students = {student_id: students[student_id]}
    elif f["q"]:
        q = f["q"].casefold()
        students = {
            sid: s
            for sid, s in students.items()
            if any(
                q in str(s[k]).casefold()
                for k in ("full_name", "admission_no", "roll_no")
            )
        }
    records = [r for r in records if r["student_id"] in students]
    return students, records, classes, subjects, years


def grouped(rows, key):
    buckets = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    return [
        dict(label=label, **summarize(items))
        for label, items in sorted(buckets.items())
    ]
