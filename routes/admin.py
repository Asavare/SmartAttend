"""HTTP routes for admin."""

from contextlib import closing
from datetime import date
import sqlite3
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from database import get_connection
from academic import current_year
from security import login_required, valid_new_password
from werkzeug.security import generate_password_hash
from validation import int_field, text_field

bp = Blueprint("admin", __name__)


@bp.route("/admin", methods=["GET"])
@login_required("admin")
def dashboard():
    with closing(get_connection()) as con, con:
        counts = {
            "students": con.execute(
                "SELECT COUNT(*) FROM students WHERE is_active = 1"
            ).fetchone()[0],
            "teachers": con.execute(
                "SELECT COUNT(*) FROM teachers WHERE is_active = 1"
            ).fetchone()[0],
            "classes": con.execute("SELECT COUNT(*) FROM classes").fetchone()[0],
            "subjects": con.execute("SELECT COUNT(*) FROM subjects").fetchone()[0],
            "attendance": con.execute("SELECT COUNT(*) FROM attendance").fetchone()[0],
        }
        school_year = current_year(con)
    return render_template(
        "admin_dashboard.html",
        counts=counts,
        school_year=school_year,
        school_date=date.today().strftime("%d %B %Y"),
    )


@bp.route("/admin/students", methods=["GET", "POST"])
@login_required("admin")
def students():
    if request.method == "POST":
        admission_no = request.form.get("admission_no", "").strip()
        full_name = request.form.get("full_name", "").strip()
        roll_no = request.form.get("roll_no", "").strip()
        class_id = request.form.get("class_id", "").strip()
        gender = request.form.get("gender", "").strip()

        if (
            not all([admission_no, full_name, roll_no, class_id, gender])
            or len(admission_no) > 80
            or len(full_name) > 150
        ):
            flash("Please complete all student fields.", "danger")
            return redirect(url_for("admin.students"))
        if gender not in ("Female", "Male"):
            flash("Please select a valid gender.", "danger")
            return redirect(url_for("admin.students"))
        try:
            roll_no = int(roll_no)
            class_id = int(class_id)
            if not 1 <= roll_no <= 1000000 or not 1 <= class_id <= 2**63 - 1:
                raise ValueError
            with closing(get_connection()) as con, con:
                con.execute(
                    """
                    INSERT INTO students(admission_no, roll_no, full_name, gender, class_id)
                    VALUES (?, ?, ?, ?, ?)
                """,
                    (admission_no, roll_no, full_name, gender, class_id),
                )
                con.commit()
            flash("Student added successfully.", "success")
        except ValueError:
            flash("Roll number and class must be valid numbers.", "danger")
        except (sqlite3.IntegrityError, OverflowError):
            flash(
                "Could not add student. Check that admission number and roll number are unique and the class exists.",
                "danger",
            )
        return redirect(url_for("admin.students"))

    q = request.args.get("q", "").strip()[:100]
    class_filter = request.args.get("class_id", default=0, type=int)
    if not 0 <= class_filter <= 2**63 - 1:
        abort(400)
    page = max(1, request.args.get("page", default=1, type=int))
    page_size = 25
    # Use literal substring matching; only retrieve the requested page.
    params = (class_filter, class_filter, q, q, q, q, q, q)
    with closing(get_connection()) as con, con:
        con.execute("BEGIN")
        total = con.execute(
            """SELECT COUNT(*) FROM students st JOIN classes c ON c.class_id=st.class_id
            WHERE st.is_active=1 AND (?=0 OR st.class_id=?) AND
            (?='' OR instr(lower(st.full_name),lower(?))>0 OR instr(lower(st.admission_no),lower(?))>0
            OR instr(CAST(st.roll_no AS TEXT),?)>0 OR instr(lower(c.grade||'-'||c.section),lower(?))>0
            OR instr(lower(st.gender),lower(?))>0)""",
            params,
        ).fetchone()[0]
        pages = max(1, (total + page_size - 1) // page_size)
        page = min(page, pages)
        students = con.execute(
            """SELECT st.student_id,st.admission_no,st.roll_no,st.full_name,st.gender,c.grade,c.section
            FROM students st JOIN classes c ON c.class_id=st.class_id
            WHERE st.is_active=1 AND (?=0 OR st.class_id=?) AND
            (?='' OR instr(lower(st.full_name),lower(?))>0 OR instr(lower(st.admission_no),lower(?))>0
            OR instr(CAST(st.roll_no AS TEXT),?)>0 OR instr(lower(c.grade||'-'||c.section),lower(?))>0
            OR instr(lower(st.gender),lower(?))>0)
            ORDER BY c.grade,c.section,st.roll_no,st.student_id LIMIT ? OFFSET ?""",
            (*params, page_size, (page - 1) * page_size),
        ).fetchall()
        classes = con.execute(
            "SELECT * FROM classes ORDER BY grade, section"
        ).fetchall()
    return render_template(
        "admin_students.html",
        students=students,
        classes=classes,
        q=q,
        class_filter=class_filter,
        page=page,
        pages=pages,
        total=total,
        page_size=page_size,
    )


@bp.route("/admin/students/<int:student_id>/edit", methods=["POST"])
@login_required("admin")
def edit_student(student_id):
    full_name = request.form.get("full_name", "").strip()
    admission_no = request.form.get("admission_no", "").strip()
    roll_no = request.form.get("roll_no", "").strip()
    class_id = request.form.get("class_id", "").strip()
    gender = request.form.get("gender", "").strip()
    try:
        roll_no, class_id = int(roll_no), int(class_id)
        if (
            not full_name
            or len(full_name) > 150
            or not admission_no
            or len(admission_no) > 80
            or not 1 <= roll_no <= 1000000
            or not 1 <= class_id <= 2**63 - 1
            or gender not in ("Female", "Male")
        ):
            raise ValueError
        with closing(get_connection()) as con, con:
            cur = con.execute(
                """
                UPDATE students SET full_name=?, admission_no=?, roll_no=?, class_id=?, gender=?
                WHERE student_id=?
            """,
                (full_name, admission_no, roll_no, class_id, gender, student_id),
            )
            if cur.rowcount == 0:
                abort(404)
            con.commit()
        flash("Student updated.", "success")
    except ValueError:
        flash("Please enter valid student details.", "danger")
    except (sqlite3.IntegrityError, OverflowError):
        flash("Update failed. Check for duplicate admission or roll numbers.", "danger")
    return redirect(url_for("admin.students"))


@bp.route("/admin/students/<int:student_id>/delete", methods=["POST"])
@login_required("admin")
def delete_student(student_id):
    # Soft-delete keeps historical attendance records intact.
    with closing(get_connection()) as con, con:
        cur = con.execute(
            "UPDATE students SET is_active=0 WHERE student_id=?", (student_id,)
        )
        if cur.rowcount == 0:
            abort(404)
        con.commit()
    flash("Student deactivated. Historical attendance has been preserved.", "success")
    return redirect(url_for("admin.students"))


@bp.route("/admin/teachers", methods=["GET", "POST"])
@login_required("admin")
def teachers():
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        employee_code = request.form.get("employee_code", "").strip().upper()
        password = request.form.get("password", "")
        if not valid_new_password(password):
            flash("Use a non-default password of 12–128 characters.", "danger")
            return redirect(url_for("admin.teachers"))
        if (
            not all([name, email, employee_code, password])
            or len(name) > 150
            or len(email) > 254
            or "@" not in email
            or len(employee_code) > 80
        ):
            flash("Complete all teacher fields.", "danger")
            return redirect(url_for("admin.teachers"))
        try:
            with closing(get_connection()) as con, con:
                con.execute(
                    """
                    INSERT INTO teachers(employee_code, full_name, email, password_hash)
                    VALUES (?, ?, ?, ?)
                """,
                    (employee_code, name, email, generate_password_hash(password)),
                )
                con.commit()
            flash("Teacher account created.", "success")
        except (sqlite3.IntegrityError, OverflowError):
            flash(
                "Could not create teacher. Employee code and email must be unique.",
                "danger",
            )
        return redirect(url_for("admin.teachers"))

    with closing(get_connection()) as con, con:
        teachers = con.execute("""
            SELECT teacher_id, employee_code, full_name, email
            FROM teachers WHERE is_active=1 ORDER BY full_name
        """).fetchall()
    return render_template("admin_teachers.html", teachers=teachers)


@bp.route("/admin/teachers/<int:teacher_id>/edit", methods=["POST"])
@login_required("admin")
def edit_teacher(teacher_id):
    name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    code = request.form.get("employee_code", "").strip().upper()
    if (
        not name
        or len(name) > 150
        or not email
        or len(email) > 254
        or "@" not in email
        or not code
        or len(code) > 80
    ):
        flash("Complete all teacher details.", "danger")
        return redirect(url_for("admin.teachers"))
    try:
        with closing(get_connection()) as con, con:
            cur = con.execute(
                """
                UPDATE teachers SET full_name=?, email=?, employee_code=? WHERE teacher_id=?
            """,
                (name, email, code, teacher_id),
            )
            if cur.rowcount == 0:
                abort(404)
            con.commit()
        flash("Teacher details updated.", "success")
    except (sqlite3.IntegrityError, OverflowError):
        flash("Update failed. Email and employee code must be unique.", "danger")
    return redirect(url_for("admin.teachers"))


@bp.route("/admin/teachers/<int:teacher_id>/delete", methods=["POST"])
@login_required("admin")
def delete_teacher(teacher_id):
    with closing(get_connection()) as con, con:
        cur = con.execute(
            "UPDATE teachers SET is_active=0 WHERE teacher_id=?", (teacher_id,)
        )
        con.execute(
            "DELETE FROM web_sessions WHERE role='teacher' AND user_id=?", (teacher_id,)
        )
        if cur.rowcount == 0:
            abort(404)
        con.commit()
    flash("Teacher deactivated.", "success")
    return redirect(url_for("admin.teachers"))


@bp.route("/admin/assignments", methods=["GET", "POST"])
@login_required("admin")
def assignments():
    if request.method == "POST":
        try:
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                year = current_year(db)
                action = request.form.get("action")
                if action == "assign":
                    tid = int_field("teacher_id")
                    cid = int_field("class_id")
                    sid = int_field("subject_id")
                    if not db.execute(
                        "SELECT 1 FROM teachers WHERE teacher_id=? AND is_active=1",
                        (tid,),
                    ).fetchone():
                        raise ValueError("Choose an active teacher.")
                    db.execute(
                        "INSERT INTO teacher_assignments(teacher_id,class_id,subject_id,academic_year,is_active) VALUES(?,?,?,?,1)",
                        (tid, cid, sid, year),
                    )
                elif action == "add_class":
                    grade = int_field("grade")
                    section = request.form.get("section")
                    if grade not in (9, 10, 11, 12) or section not in tuple("ABCDE"):
                        raise ValueError("Choose an allowed class and section.")
                    db.execute(
                        "INSERT INTO classes(grade,section) VALUES(?,?)",
                        (grade, section),
                    )
                elif action == "add_subject":
                    db.execute(
                        "INSERT INTO subjects(subject_name) VALUES(?)",
                        (text_field("subject_name", 100),),
                    )
                else:
                    raise ValueError("Invalid action.")
            flash("School records updated.", "success")
        except (ValueError, sqlite3.IntegrityError) as e:
            flash(
                str(e)
                if isinstance(e, ValueError)
                else "Duplicate or invalid assignment, class or subject.",
                "danger",
            )
        return redirect(url_for("admin.assignments"))
    with closing(get_connection()) as db:
        year = current_year(db)
        assignments = db.execute(
            """SELECT ta.assignment_id,t.full_name,t.employee_code,c.grade,c.section,s.subject_name,ta.academic_year
          FROM teacher_assignments ta JOIN teachers t USING(teacher_id) JOIN classes c USING(class_id) JOIN subjects s USING(subject_id)
          WHERE ta.is_active=1 AND ta.academic_year=? ORDER BY c.grade,c.section,s.subject_name""",
            (year,),
        ).fetchall()
        teachers = db.execute(
            "SELECT teacher_id,full_name,employee_code FROM teachers WHERE is_active=1 ORDER BY full_name"
        ).fetchall()
        classes = db.execute("SELECT * FROM classes ORDER BY grade,section").fetchall()
        subjects = db.execute("SELECT * FROM subjects ORDER BY subject_name").fetchall()
    return render_template(
        "admin_assignments.html",
        assignments=assignments,
        teachers=teachers,
        classes=classes,
        subjects=subjects,
        academic_year=year,
    )


@bp.route("/admin/assignments/<int:assignment_id>/delete", methods=["POST"])
@login_required("admin")
def delete_assignment(assignment_id):
    with closing(get_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM correction_requests WHERE assignment_id=? AND status='Pending'",
            (assignment_id,),
        ).fetchone():
            flash(
                "Review pending corrections before removing the assignment.", "danger"
            )
            return redirect(url_for("admin.assignments"))
        if not db.execute(
            "UPDATE teacher_assignments SET is_active=0 WHERE assignment_id=? AND academic_year=? AND is_active=1",
            (assignment_id, current_year(db)),
        ).rowcount:
            abort(404)
    flash("Assignment removed. Historical attendance preserved.", "success")
    return redirect(url_for("admin.assignments"))
