"""HTTP routes for teacher."""

from contextlib import closing
from datetime import date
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
from academic import bounds, current_year, setting
from security import login_required
from services.attendance import (
    STATUSES,
    assignment_rows,
    owned_assignment,
    active_roster,
    previous_assignment_record,
    write_changes,
    daily_schedule,
    teacher_reminders,
    teacher_student_items,
    register_version,
)
from services.reporting import summarize
from validation import parse_day, text_field

bp = Blueprint("teacher", __name__)


@bp.route("/teacher", methods=["GET"])
@login_required("teacher")
def dashboard():
    with closing(get_connection()) as db:
        tid = session["user_id"]
        year = current_year(db)
        assignments = assignment_rows(db, tid)
        today, holiday = daily_schedule(db, tid, date.today())
        reminders = teacher_reminders(db, tid, today)
        alerts = sum(bool(x["flags"]) for x in teacher_student_items(db, tid))
    return render_template(
        "teacher_dashboard.html",
        assignments=assignments,
        today=today,
        holiday=holiday,
        reminders=reminders,
        year=year,
        today_date=date.today().isoformat(),
        alerts=alerts,
        can_mark=bounds(year)[0] <= date.today() <= bounds(year)[1],
    )


@bp.route("/teacher/schedule", methods=["GET"])
@login_required("teacher")
def schedule():
    try:
        day = parse_day(request.args.get("day", date.today().isoformat()))
    except ValueError as e:
        abort(400, str(e))
    with closing(get_connection()) as db:
        year = current_year(db)
        items, holiday = daily_schedule(db, session["user_id"], day)
        weekly = db.execute(
            """SELECT sl.*,c.grade,c.section,s.subject_name FROM timetable_slots sl JOIN teacher_assignments ta USING(assignment_id)
          JOIN classes c USING(class_id) JOIN subjects s USING(subject_id)
          WHERE ta.teacher_id=? AND ta.is_active=1 AND ta.academic_year=? AND sl.valid_until IS NULL
          ORDER BY sl.weekday,sl.starts_at""",
            (session["user_id"], year),
        ).fetchall()
    return render_template(
        "school_schedule.html",
        items=items,
        holiday=holiday,
        weekly=weekly,
        day=day.isoformat(),
        year=year,
        today_date=date.today().isoformat(),
    )


@bp.route("/teacher/attendance/<int:assignment_id>", methods=["GET", "POST"])
@login_required("teacher")
def mark_attendance(assignment_id):
    try:
        day = parse_day(request.args.get("day", date.today().isoformat()))
    except ValueError as e:
        abort(400, str(e))
    saving = request.method == "POST"
    with closing(get_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE" if saving else "BEGIN")
        a = owned_assignment(db, assignment_id, session["user_id"])
        ys, ye = bounds(a["academic_year"])
        if day > date.today() or not ys <= day <= ye:
            abort(400, "Choose a non-future date in the current academic year.")
        daystr = day.isoformat()
        previous = previous_assignment_record(db, a, daystr)
        holiday = db.execute(
            "SELECT title FROM school_holidays WHERE holiday_date=?", (daystr,)
        ).fetchone()
        roster = active_roster(db, a, daystr)
        version = register_version(db, assignment_id, daystr, roster)
        days = int(setting(db, "correction_days", "2"))
        locked = (date.today() - day).days > days and any(
            r["status"] is not None for r in roster
        )
        pending = db.execute(
            "SELECT request_id FROM correction_requests WHERE assignment_id=? AND attendance_date=? AND status='Pending'",
            (assignment_id, daystr),
        ).fetchone()
        if saving:
            if previous or holiday or pending:
                abort(409, "This register cannot be changed right now.")
            if not roster:
                abort(400, "No active students.")
            if request.form.get("register_version") != version:
                abort(409, "Attendance or roster changed. Reload the register.")
            changes = []
            for r in roster:
                new = request.form.get("s" + str(r["student_id"]))
                if new not in STATUSES:
                    abort(400, "Select a status for every student.")
                if new != r["status"]:
                    changes.append((r["student_id"], r["status"], new))
            if changes:
                needs_approval = locked and any(
                    old is not None for _, old, _ in changes
                )
                if needs_approval:
                    try:
                        reason = text_field("reason", 500)
                    except ValueError as e:
                        flash(str(e), "danger")
                        return redirect(
                            url_for(
                                "teacher.mark_attendance",
                                assignment_id=assignment_id,
                                day=daystr,
                            )
                        )
                    rid = db.execute(
                        """INSERT INTO correction_requests(teacher_id,assignment_id,attendance_date,reason)
                        VALUES(?,?,?,?)""",
                        (session["user_id"], assignment_id, daystr, reason),
                    ).lastrowid
                    db.executemany(
                        "INSERT INTO correction_items(request_id,student_id,old_status,new_status) VALUES(?,?,?,?)",
                        [(rid, sid, old, new) for sid, old, new in changes],
                    )
                    flash(
                        "Correction request submitted. Existing records are unchanged pending admin review.",
                        "success",
                    )
                else:
                    write_changes(db, assignment_id, daystr, changes, "Teacher save")
                    flash("Attendance saved.", "success")
            else:
                flash("No changes to save.", "success")
            return redirect(
                url_for(
                    "teacher.mark_attendance", assignment_id=assignment_id, day=daystr
                )
            )
    return render_template(
        "attendance_register.html",
        a=a,
        rows=roster,
        options=STATUSES,
        day=daystr,
        today=min(date.today(), ye).isoformat(),
        register_version=version,
        min_day=ys.isoformat(),
        locked=locked,
        days=days,
        previous=previous,
        holiday=holiday,
        pending=pending,
    )


@bp.route("/teacher/students", methods=["GET"])
@login_required("teacher")
def students():
    q = request.args.get("q", "").strip().casefold()[:100]
    only = request.args.get("alerts") == "1"
    with closing(get_connection()) as db:
        items = teacher_student_items(db, session["user_id"])
    if q:
        items = [
            s
            for s in items
            if q
            in (
                s["full_name"] + " " + s["admission_no"] + " " + str(s["roll_no"])
            ).casefold()
        ]
    if only:
        items = [s for s in items if s["flags"]]
    items.sort(
        key=lambda s: (
            not bool(s["flags"]),
            s["grade"],
            s["section"],
            s["subject_name"],
            s["roll_no"],
        )
    )
    return render_template(
        "school_students.html",
        items=items,
        q=request.args.get("q", "")[:100],
        only=only,
    )


@bp.route("/teacher/students/<int:aid>/<int:sid>", methods=["GET", "POST"])
@login_required("teacher")
def student(aid, sid):
    with closing(get_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
        a = owned_assignment(db, aid, session["user_id"])
        st = db.execute(
            "SELECT * FROM students WHERE student_id=? AND class_id=? AND is_active=1",
            (sid, a["class_id"]),
        ).fetchone()
        if not st:
            abort(403)
        if request.method == "POST":
            try:
                note = text_field("note", 1000)
            except ValueError as e:
                flash(str(e), "danger")
                return redirect(url_for("teacher.student", aid=aid, sid=sid))
            db.execute(
                "INSERT INTO teacher_notes(teacher_id,assignment_id,student_id,note) VALUES(?,?,?,?)",
                (session["user_id"], aid, sid, note),
            )
            flash("Private note saved.", "success")
            return redirect(url_for("teacher.student", aid=aid, sid=sid))
        records = db.execute(
            "SELECT attendance_date,status FROM attendance WHERE assignment_id=? AND student_id=? ORDER BY attendance_date DESC",
            (aid, sid),
        ).fetchall()
        notes = db.execute(
            "SELECT * FROM teacher_notes WHERE teacher_id=? AND assignment_id=? AND student_id=? ORDER BY note_id DESC",
            (session["user_id"], aid, sid),
        ).fetchall()
    return render_template(
        "school_student.html",
        a=a,
        st=st,
        records=records,
        notes=notes,
        metrics=summarize(records),
        year=a["academic_year"],
    )


@bp.route("/teacher/profile", methods=["GET"])
@login_required("teacher")
def profile():
    with closing(get_connection()) as db:
        teacher = db.execute(
            "SELECT teacher_id,employee_code,full_name,email FROM teachers WHERE teacher_id=?",
            (session["user_id"],),
        ).fetchone()
        assignments = assignment_rows(db, session["user_id"])
        total = db.execute(
            """SELECT COUNT(*) FROM attendance x JOIN teacher_assignments ta USING(assignment_id)
           WHERE ta.teacher_id=? AND ta.is_active=1 AND ta.academic_year=?""",
            (session["user_id"], current_year(db)),
        ).fetchone()[0]
        requests = db.execute(
            """SELECT r.*,c.grade,c.section,s.subject_name FROM correction_requests r
          JOIN teacher_assignments ta USING(assignment_id) JOIN classes c USING(class_id) JOIN subjects s USING(subject_id)
          WHERE r.teacher_id=? ORDER BY r.request_id DESC LIMIT 50""",
            (session["user_id"],),
        ).fetchall()
    return render_template(
        "school_profile.html",
        teacher=teacher,
        assignments=assignments,
        total=total,
        requests=requests,
    )
