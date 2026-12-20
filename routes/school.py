"""HTTP routes for school."""

from contextlib import closing
from datetime import date, timedelta
import sqlite3
from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
    Response,
)
from database import get_connection
from academic import bounds, current_year, setting
from security import login_required, rate_limit, clear_account_limit, verify_password
from collections import Counter
from io import StringIO
import csv
from services.attendance import (
    assignment_rows,
    active_roster,
    previous_assignment_record,
    write_changes,
    add_slot,
)
from services.promotion import promotion_plan, perform_promotion
from validation import int_field, parse_day, text_field

bp = Blueprint("school", __name__)


@bp.route("/admin/advanced", methods=["GET"])
@login_required("admin")
def operations():
    with closing(get_connection()) as db:
        year = current_year(db)
        pending = db.execute(
            "SELECT COUNT(*) FROM correction_requests WHERE status='Pending'"
        ).fetchone()[0]
        slots = db.execute(
            """SELECT COUNT(*) FROM timetable_slots sl JOIN teacher_assignments ta USING(assignment_id)
                           WHERE sl.valid_until IS NULL AND ta.is_active=1 AND ta.academic_year=?""",
            (year,),
        ).fetchone()[0]
    return render_template("school_admin.html", year=year, pending=pending, slots=slots)


@bp.route("/admin/timetable", methods=["GET", "POST"])
@login_required("admin")
def timetable():
    if request.method == "POST":
        try:
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                year = current_year(db)
                ys, ye = bounds(year)
                action = request.form.get("action")
                if action == "add":
                    add_slot(
                        db,
                        int_field("assignment_id"),
                        int_field("weekday"),
                        request.form.get("starts_at", ""),
                        request.form.get("ends_at", ""),
                        parse_day(request.form.get("valid_from", "")),
                    )
                elif action == "remove":
                    cur = db.execute(
                        """UPDATE timetable_slots SET valid_until=? WHERE slot_id=? AND valid_until IS NULL AND assignment_id IN
                       (SELECT assignment_id FROM teacher_assignments WHERE academic_year=?)""",
                        (
                            (date.today() - timedelta(days=1)).isoformat(),
                            int_field("slot_id"),
                            year,
                        ),
                    )
                    if not cur.rowcount:
                        raise ValueError("Slot not found.")
                elif action == "generate":
                    effective = parse_day(request.form.get("valid_from", ""))
                    if not ys <= effective <= ye:
                        raise ValueError("Effective date must be in the current year.")
                    if db.execute(
                        """SELECT 1 FROM timetable_slots sl JOIN teacher_assignments ta USING(assignment_id)
                       WHERE ta.academic_year=? AND ta.is_active=1 AND (sl.valid_until IS NULL OR sl.valid_until>=?) LIMIT 1""",
                        (year, effective.isoformat()),
                    ).fetchone():
                        raise ValueError(
                            "Generate only when no effective slots exist; remove existing slots first."
                        )
                    assignments = assignment_rows(db)
                    if not assignments:
                        raise ValueError("No active assignments.")
                    times = [
                        ("08:00", "08:40"),
                        ("08:45", "09:25"),
                        ("09:30", "10:10"),
                        ("10:15", "10:55"),
                        ("11:10", "11:50"),
                        ("11:55", "12:35"),
                        ("12:40", "13:20"),
                        ("13:25", "14:05"),
                        ("14:10", "14:50"),
                        ("14:55", "15:35"),
                    ]
                    for weekday in range(5):
                        busy = set()
                        for a in assignments:
                            for i, (starts, ends) in enumerate(times):
                                c = ("c", a["class_id"], i)
                                t = ("t", a["teacher_id"], i)
                                if c not in busy and t not in busy:
                                    add_slot(
                                        db,
                                        a["assignment_id"],
                                        weekday,
                                        starts,
                                        ends,
                                        effective,
                                    )
                                    busy.update((c, t))
                                    break
                            else:
                                raise ValueError(
                                    "Demo timetable cannot fit all assignments into available slots."
                                )
                elif action == "holiday":
                    day = parse_day(request.form.get("holiday_date"))
                    if not ys <= day <= ye:
                        raise ValueError("Holiday must be in the current year.")
                    db.execute(
                        "INSERT INTO school_holidays(holiday_date,title) VALUES(?,?)",
                        (day.isoformat(), text_field("title", 100)),
                    )
                elif action == "unholiday":
                    db.execute(
                        "DELETE FROM school_holidays WHERE holiday_date=? AND holiday_date BETWEEN ? AND ?",
                        (
                            request.form.get("holiday_date"),
                            ys.isoformat(),
                            ye.isoformat(),
                        ),
                    )
                else:
                    raise ValueError("Unknown action.")
            flash("Timetable updated.", "success")
        except (ValueError, sqlite3.IntegrityError) as e:
            flash(
                str(e)
                if isinstance(e, ValueError)
                else "Duplicate or invalid timetable entry.",
                "danger",
            )
        return redirect(url_for("school.timetable"))
    with closing(get_connection()) as db:
        year = current_year(db)
        ys, ye = bounds(year)
        assignments = assignment_rows(db)
        slots = db.execute(
            """SELECT sl.*,c.grade,c.section,s.subject_name,t.full_name teacher_name FROM timetable_slots sl
          JOIN teacher_assignments ta USING(assignment_id) JOIN classes c USING(class_id) JOIN subjects s USING(subject_id)
          JOIN teachers t USING(teacher_id) WHERE ta.academic_year=? AND ta.is_active=1 AND t.is_active=1 AND sl.valid_until IS NULL
          ORDER BY sl.weekday,sl.starts_at,c.grade,c.section""",
            (year,),
        ).fetchall()
        holidays = db.execute(
            "SELECT * FROM school_holidays WHERE holiday_date BETWEEN ? AND ? ORDER BY holiday_date",
            (ys.isoformat(), ye.isoformat()),
        ).fetchall()
    return render_template(
        "school_timetable.html",
        year=year,
        ys=ys.isoformat(),
        ye=ye.isoformat(),
        effective=max(ys, date.today()).isoformat(),
        assignments=assignments,
        slots=slots,
        holidays=holidays,
    )


@bp.route("/admin/leave", methods=["GET", "POST"])
@login_required("admin")
def leave():
    if request.method == "POST":
        try:
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                year = current_year(db)
                ys, ye = bounds(year)
                if request.form.get("action") == "revoke":
                    if not db.execute(
                        "UPDATE student_leave SET is_active=0 WHERE leave_id=? AND academic_year=? AND is_active=1",
                        (int_field("leave_id"), year),
                    ).rowcount:
                        raise ValueError("Leave not found.")
                else:
                    sid = int_field("student_id")
                    start = parse_day(request.form.get("start"))
                    end = parse_day(request.form.get("end"))
                    if not ys <= start <= end <= ye:
                        raise ValueError(
                            "Leave dates must fall within the active academic year."
                        )
                    if not db.execute(
                        "SELECT 1 FROM students WHERE student_id=? AND is_active=1",
                        (sid,),
                    ).fetchone():
                        raise ValueError("Select an active student.")
                    if db.execute(
                        "SELECT 1 FROM student_leave WHERE student_id=? AND is_active=1 AND academic_year=? AND starts_on<=? AND ends_on>=?",
                        (sid, year, end.isoformat(), start.isoformat()),
                    ).fetchone():
                        raise ValueError("Leave overlaps an existing approval.")
                    db.execute(
                        "INSERT INTO student_leave(student_id,academic_year,starts_on,ends_on,reason,approved_by) VALUES(?,?,?,?,?,?)",
                        (
                            sid,
                            year,
                            start.isoformat(),
                            end.isoformat(),
                            text_field("reason", 300),
                            session["user_id"],
                        ),
                    )
            flash("Leave record updated.", "success")
        except ValueError as e:
            flash(str(e), "danger")
        return redirect(url_for("school.leave"))
    with closing(get_connection()) as db:
        year = current_year(db)
        students = db.execute(
            """SELECT st.student_id,st.admission_no,st.full_name,c.grade,c.section FROM students st JOIN classes c USING(class_id) WHERE st.is_active=1 ORDER BY c.grade,c.section,st.roll_no"""
        ).fetchall()
        leaves = db.execute(
            "SELECT l.*,st.full_name,st.admission_no FROM student_leave l JOIN students st USING(student_id) WHERE l.academic_year=? ORDER BY leave_id DESC",
            (year,),
        ).fetchall()
    return render_template(
        "school_leave.html", students=students, leaves=leaves, year=year
    )


@bp.route("/admin/corrections", methods=["GET", "POST"])
@login_required("admin")
def corrections():
    if request.method == "POST":
        try:
            rid = int_field("request_id")
            action = request.form.get("action")
            note = text_field("review_note", 500, required=False)
            if action not in ("approve", "reject"):
                raise ValueError("Invalid decision.")
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                r = db.execute(
                    "SELECT * FROM correction_requests WHERE request_id=? AND status='Pending'",
                    (rid,),
                ).fetchone()
                if not r:
                    raise ValueError("Request is no longer pending.")
                if action == "approve":
                    a = db.execute(
                        """SELECT ta.* FROM teacher_assignments ta JOIN teachers t USING(teacher_id)
                      WHERE ta.assignment_id=? AND ta.teacher_id=? AND ta.is_active=1 AND t.is_active=1 AND ta.academic_year=?""",
                        (r["assignment_id"], r["teacher_id"], current_year(db)),
                    ).fetchone()
                    if not a:
                        raise ValueError(
                            "Assignment is no longer active; reject this request."
                        )
                    if previous_assignment_record(db, a, r["attendance_date"]):
                        raise ValueError(
                            "Attendance is linked to another assignment. Reject the request."
                        )
                    if db.execute(
                        "SELECT 1 FROM school_holidays WHERE holiday_date=?",
                        (r["attendance_date"],),
                    ).fetchone():
                        raise ValueError(
                            "This date is now a holiday. Reject the request."
                        )
                    roster = {
                        s["student_id"]: s
                        for s in active_roster(db, a, r["attendance_date"])
                    }
                    changes = []
                    for item in db.execute(
                        "SELECT * FROM correction_items WHERE request_id=? ORDER BY student_id",
                        (rid,),
                    ):
                        s = roster.get(item["student_id"])
                        if s is None or s["status"] != item["old_status"]:
                            raise ValueError(
                                "Roster or attendance changed. Reject this stale request."
                            )
                        changes.append(
                            (s["student_id"], item["old_status"], item["new_status"])
                        )
                    if not changes:
                        raise ValueError("No changes requested.")
                    write_changes(
                        db,
                        a["assignment_id"],
                        r["attendance_date"],
                        changes,
                        "Admin-approved correction",
                    )
                db.execute(
                    """UPDATE correction_requests SET status=?,reviewed_at=CURRENT_TIMESTAMP,reviewed_by=?,review_note=? WHERE request_id=?""",
                    (
                        "Approved" if action == "approve" else "Rejected",
                        session["user_id"],
                        note,
                        rid,
                    ),
                )
            flash("Correction request reviewed.", "success")
        except ValueError as e:
            flash(str(e), "danger")
        return redirect(url_for("school.corrections"))
    with closing(get_connection()) as db:
        reqs = [
            dict(r, items=[])
            for r in db.execute("""SELECT r.*,t.full_name teacher_name,c.grade,c.section,s.subject_name
            FROM correction_requests r JOIN teachers t ON t.teacher_id=r.teacher_id JOIN teacher_assignments ta USING(assignment_id)
            JOIN classes c USING(class_id) JOIN subjects s USING(subject_id)
            ORDER BY CASE WHEN r.status='Pending' THEN 0 ELSE 1 END,r.request_id DESC LIMIT 100""")
        ]
        for r in reqs:
            r["items"] = db.execute(
                """SELECT i.*,st.full_name,st.admission_no FROM correction_items i JOIN students st USING(student_id)
               WHERE request_id=? ORDER BY st.full_name""",
                (r["request_id"],),
            ).fetchall()
    return render_template("school_corrections.html", reqs=reqs)


@bp.route("/admin/attendance-audit", methods=["GET"])
@login_required("admin")
def audit():
    q = request.args.get("q", "").strip()[:100]
    with closing(get_connection()) as db:
        rows = db.execute(
            """SELECT log.*,st.full_name,st.admission_no,c.grade,c.section,s.subject_name,ta.academic_year
             FROM attendance_changes log JOIN students st USING(student_id) JOIN teacher_assignments ta USING(assignment_id)
             JOIN classes c USING(class_id) JOIN subjects s USING(subject_id)
             WHERE ?='' OR st.admission_no LIKE ? OR st.full_name LIKE ? OR log.actor_name LIKE ?
             ORDER BY change_id DESC LIMIT 500""",
            (q, *["%" + q + "%"] * 3),
        ).fetchall()
    return render_template("school_audit.html", rows=rows, q=q)


@bp.route("/admin/reactivate", methods=["GET", "POST"])
@login_required("admin")
def reactivate():
    if request.method == "POST":
        try:
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                kind = request.form.get("kind")
                if kind == "teacher":
                    changed = db.execute(
                        "UPDATE teachers SET is_active=1 WHERE teacher_id=? AND is_active=0",
                        (int_field("teacher_id"),),
                    ).rowcount
                elif kind == "student":
                    roll = int_field("roll_no")
                    cid = int_field("class_id")
                    if (
                        roll < 1
                        or not db.execute(
                            "SELECT 1 FROM classes WHERE class_id=?", (cid,)
                        ).fetchone()
                    ):
                        raise ValueError(
                            "Select a valid class and positive roll number."
                        )
                    changed = db.execute(
                        "UPDATE students SET class_id=?,roll_no=?,is_active=1 WHERE student_id=? AND is_active=0",
                        (cid, roll, int_field("student_id")),
                    ).rowcount
                else:
                    raise ValueError("Invalid account type.")
                if not changed:
                    raise ValueError("Inactive account not found.")
            flash("Account reactivated.", "success")
        except (ValueError, sqlite3.IntegrityError) as e:
            flash(
                str(e)
                if isinstance(e, ValueError)
                else "Class and roll number already occupied.",
                "danger",
            )
        return redirect(url_for("school.reactivate"))
    with closing(get_connection()) as db:
        students = db.execute(
            "SELECT st.*,c.grade,c.section FROM students st JOIN classes c USING(class_id) WHERE st.is_active=0 ORDER BY st.full_name"
        ).fetchall()
        teachers = db.execute(
            "SELECT teacher_id,employee_code,full_name,email FROM teachers WHERE is_active=0 ORDER BY full_name"
        ).fetchall()
        classes = db.execute("SELECT * FROM classes ORDER BY grade,section").fetchall()
    return render_template(
        "school_reactivate.html", students=students, teachers=teachers, classes=classes
    )


@bp.route("/admin/academic-settings", methods=["GET", "POST"])
@login_required("admin")
def settings():
    if request.method == "POST":
        try:
            days = int_field("correction_days")
            threshold = int_field("shortage_threshold")
            if not 0 <= days <= 30 or not 0 <= threshold <= 100:
                raise ValueError(
                    "Correction window must be 0–30 days; threshold 0–100%."
                )
            with closing(get_connection()) as db, db:
                db.executemany(
                    "UPDATE school_settings SET value=? WHERE key=?",
                    [
                        (str(days), "correction_days"),
                        (str(threshold), "shortage_threshold"),
                    ],
                )
            flash("Settings saved.", "success")
        except ValueError as e:
            flash(str(e), "danger")
        return redirect(url_for("school.settings"))
    with closing(get_connection()) as db:
        year = current_year(db)
        days = setting(db, "correction_days", "2")
        threshold = setting(db, "shortage_threshold", "75")
    return render_template(
        "school_settings.html", year=year, days=days, threshold=threshold
    )


@bp.route("/admin/promote", methods=["GET", "POST"])
@login_required("admin")
def promote():
    if request.method == "POST":
        try:
            retain = {
                s.strip().upper()
                for s in request.form.get("retain", "").replace("\n", ",").split(",")
                if s.strip()
            }
            copied = request.form.get("copy") == "1"
            action = request.form.get("action")
            if len(retain) > 2000:
                raise ValueError("Too many retention codes.")
            verified_hash = None
            if action == "apply":
                password = request.form.get("admin_password", "")
                attempt = rate_limit("promotion", str(session["user_id"]))
                with closing(get_connection()) as db:
                    row = db.execute(
                        "SELECT password_hash FROM admin_users WHERE admin_id=? AND is_active=1",
                        (session["user_id"],),
                    ).fetchone()
                if (
                    not row
                    or not 1 <= len(password) <= 128
                    or not verify_password(password, row[0])
                ):
                    raise ValueError(
                        "Administrator password is incorrect. Preview the promotion again."
                    )
                verified_hash = row[0]
                clear_account_limit(attempt)
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE" if action == "apply" else "BEGIN")
                year, target, plan, assignments, slots, digest = promotion_plan(
                    db, retain, copied
                )
                counts = Counter(p["action"] for p in plan)
                if action == "preview":
                    session["promotion_preview"] = digest
                    return render_template(
                        "school_promote.html",
                        year=year,
                        target=target,
                        plan=plan,
                        counts=counts,
                        retained=",".join(sorted(retain)),
                        copied=copied,
                        copy_count=len(assignments),
                        slot_count=len(slots),
                        early=date.today() <= bounds(year)[1],
                        digest=digest,
                        batches=[],
                    )
                if (
                    action != "apply"
                    or session.get("promotion_preview") != digest
                    or request.form.get("digest") != digest
                ):
                    raise ValueError(
                        "Preview missing or stale. Review the promotion again."
                    )
                if request.form.get("confirm", "").strip() != target:
                    raise ValueError("Type the new academic year exactly.")
                if date.today() <= bounds(year)[1] and request.form.get("early") != "1":
                    raise ValueError(
                        "Confirm early rollover explicitly; the current session has not ended."
                    )
                if not db.execute(
                    "SELECT 1 FROM admin_users WHERE admin_id=? AND is_active=1 AND password_hash=?",
                    (session["user_id"], verified_hash),
                ).fetchone():
                    abort(403)
                perform_promotion(db, year, target, plan, assignments, slots)
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Promotion violates database integrity.")
                session.pop("promotion_preview", None)
            flash(
                f"Promoted {counts['promote']}, retained {counts['retain']}, graduated {counts['graduate']}. Active academic year is now {target}.",
                "success",
            )
        except (ValueError, sqlite3.IntegrityError) as e:
            flash(
                str(e)
                if isinstance(e, ValueError)
                else "Promotion conflict. No records changed.",
                "danger",
            )
        return redirect(url_for("school.promote"))
    with closing(get_connection()) as db:
        year = current_year(db)
        last = int(year.split("-")[1])
        target = f"{last}-{last + 1}"
        batches = db.execute(
            "SELECT * FROM promotion_batches ORDER BY batch_id DESC"
        ).fetchall()
    return render_template(
        "school_promote.html", year=year, target=target, plan=None, batches=batches
    )


@bp.route("/admin/promotion-history/<int:batch_id>", methods=["GET"])
@login_required("admin")
def promotion_history(batch_id):
    with closing(get_connection()) as db:
        batch = db.execute(
            "SELECT * FROM promotion_batches WHERE batch_id=?", (batch_id,)
        ).fetchone()
        if not batch:
            abort(404)
        items = db.execute(
            """SELECT i.*,st.full_name,st.admission_no,a.grade old_grade,a.section old_section,b.grade new_grade,b.section new_section
          FROM promotion_items i JOIN students st USING(student_id) JOIN classes a ON a.class_id=i.from_class JOIN classes b ON b.class_id=i.to_class
          WHERE batch_id=? ORDER BY a.grade,a.section,i.from_roll""",
            (batch_id,),
        ).fetchall()
    return render_template("school_promotion_history.html", batch=batch, items=items)


@bp.route("/admin/import-students", methods=["GET", "POST"])
@login_required("admin")
def import_students():
    if request.method == "POST":
        try:
            upload = request.files.get("csv")
            if not upload:
                raise ValueError("Choose a CSV file.")
            raw = upload.read(1_000_001)
            if len(raw) > 1_000_000:
                raise ValueError("CSV must be under 1 MB.")
            reader = csv.DictReader(StringIO(raw.decode("utf-8-sig")))
            headers = [
                "admission_no",
                "full_name",
                "roll_no",
                "grade",
                "section",
                "gender",
            ]
            if reader.fieldnames != headers:
                raise ValueError("CSV columns must be: " + ", ".join(headers))
            values = []
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                classes = {
                    (r["grade"], r["section"]): r["class_id"]
                    for r in db.execute("SELECT * FROM classes")
                }
                for i, row in enumerate(reader, 2):
                    if len(values) >= 2000:
                        raise ValueError("Limit 2,000 rows per import.")
                    try:
                        if None in row or any(row[key] is None for key in headers):
                            raise ValueError
                        admission = row["admission_no"].strip()
                        name = row["full_name"].strip()
                        roll = int(row["roll_no"])
                        grade = int(row["grade"])
                        section = row["section"].strip().upper()
                        gender = row["gender"].strip().title()
                        if (
                            not admission
                            or len(admission) > 80
                            or not name
                            or len(name) > 150
                            or not 1 <= roll <= 1000000
                            or gender not in ("Male", "Female")
                            or (grade, section) not in classes
                        ):
                            raise ValueError
                        values.append(
                            (admission, roll, name, gender, classes[(grade, section)])
                        )
                    except (ValueError, TypeError):
                        raise ValueError(f"Invalid CSV data on row {i}.")
                if not values:
                    raise ValueError("No students in file.")
                db.executemany(
                    "INSERT INTO students(admission_no,roll_no,full_name,gender,class_id) VALUES(?,?,?,?,?)",
                    values,
                )
            flash(f"Imported {len(values)} students.", "success")
        except (
            ValueError,
            UnicodeError,
            sqlite3.IntegrityError,
            OverflowError,
            csv.Error,
        ) as e:
            flash(
                str(e)
                if isinstance(e, ValueError)
                else "Invalid CSV or duplicate admission/roll number. Nothing imported.",
                "danger",
            )
        return redirect(url_for("school.import_students"))
    return render_template("school_import.html")


@bp.route("/admin/import-students/sample.csv", methods=["GET"])
@login_required("admin")
def sample_csv():
    return Response(
        "admission_no,full_name,roll_no,grade,section,gender\nDEMO-NEW-001,Example Student,999,9,A,Female\n",
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=student_import_sample.csv"
        },
    )
