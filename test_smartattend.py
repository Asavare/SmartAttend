"""Safe regression tests using a newly seeded temporary database, never your school database."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile


def run_isolated():
    root = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="smartattend-tests-") as folder:
        target = Path(folder)
        for item in root.iterdir():
            if item.is_file() and item.suffix in {".py", ".sql", ".txt"}:
                shutil.copy2(item, target / item.name)
        for name in ("templates", "static", "routes", "services"):
            shutil.copytree(root / name, target / name)
        env = os.environ.copy()
        for key in (
            "SMARTATTEND_SECRET_KEY",
            "SMARTATTEND_HTTPS",
            "SMARTATTEND_TRUSTED_HOSTS",
        ):
            env.pop(key, None)
        subprocess.run([sys.executable, "seed.py"], cwd=target, env=env, check=True)
        subprocess.run(
            [sys.executable, "test_smartattend.py", "--isolated"],
            cwd=target,
            env=env,
            check=True,
        )


def run_checks():
    from app import app
    from database import get_connection
    from contextlib import closing
    from datetime import date
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from academic import backup_file
    from services.attendance import daily_schedule
    from html.parser import HTMLParser
    import re
    import time

    app.testing = True
    # Fixed clock for this isolated synthetic fixture, so future CI runs do not
    # depend on the real calendar or the demonstration academic year's end.
    from importlib import import_module

    class FixtureDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 21)

    date = FixtureDate
    for name in (
        "academic",
        "routes.admin",
        "routes.teacher",
        "routes.school",
        "services.attendance",
        "services.promotion",
        "services.reporting",
    ):
        module = import_module(name)
        if hasattr(module, "date"):
            module.date = FixtureDate

    class Forms(HTMLParser):
        def __init__(self):
            super().__init__()
            self.forms = []
            self.current = None

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "form":
                self.current = [attrs.get("method", "get").lower(), False]
            if (
                tag == "input"
                and self.current
                and attrs.get("name") == "csrf_token"
                and attrs.get("value")
            ):
                self.current[1] = True

        def handle_endtag(self, tag):
            if tag == "form" and self.current:
                self.forms.append(self.current)
                self.current = None

    checks = 0

    def check(condition, message):
        nonlocal checks
        assert condition, message
        checks += 1

    def token(client, path="/login"):
        response = client.get(path)
        match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
        assert match, (path, response.status_code)
        return match.group(1).decode()

    def login(client, role, identity, password):
        return client.post(
            "/login",
            data={
                "role": role,
                "identity": identity,
                "password": password,
                "csrf_token": token(client),
            },
        )

    def page(client, path):
        r = client.get(path)
        check(r.status_code == 200, f"{path}: {r.status_code}")
        check(
            b"Phase 9" not in r.data and b"Phase 7" not in r.data,
            f"Development label: {path}",
        )
        forms = Forms()
        forms.feed(r.get_data(as_text=True))
        check(
            all(protected for method, protected in forms.forms if method == "post"),
            f"Unprotected form: {path}",
        )
        check(
            b"onsubmit=" not in r.data
            and b"onclick=" not in r.data
            and b'style="' not in r.data,
            f"Inline CSP violation: {path}",
        )
        return r

    admin = app.test_client()
    teacher = app.test_client()
    anonymous = app.test_client()
    check(anonymous.get("/admin").status_code == 302, "Anonymous admin access")
    check(
        anonymous.post(
            "/login",
            data={"role": "admin", "identity": "admin", "password": "Admin@123"},
        ).status_code
        == 403,
        "Login CSRF",
    )
    check(
        anonymous.get("/login", headers={"Host": "untrusted.example"}).status_code
        == 400,
        "Host validation",
    )
    response = page(anonymous, "/login")
    check(
        "frame-ancestors 'none'" in response.headers["Content-Security-Policy"], "CSP"
    )
    check(response.headers["Cache-Control"] == "no-store, private", "Cache control")
    check(response.headers["X-Content-Type-Options"] == "nosniff", "No sniff")
    response = login(admin, "admin", "admin", "Admin@123")
    check(response.status_code == 302 and response.location == "/admin", "Admin login")
    cookie = response.headers.get("Set-Cookie", "")
    check("HttpOnly" in cookie and "SameSite=Lax" in cookie, "Cookie attributes")
    for path in [
        "/admin",
        "/admin/students",
        "/admin/teachers",
        "/admin/assignments",
        "/admin/advanced",
        "/admin/timetable",
        "/admin/leave",
        "/admin/corrections",
        "/admin/attendance-audit",
        "/admin/reactivate",
        "/admin/academic-settings",
        "/admin/promote",
        "/admin/import-students",
        "/account/password",
        "/reports",
        "/reports/student/1",
    ]:
        page(admin, path)

    directory = admin.get("/admin/students")
    check(
        directory.data.count(b'/edit"') == 25,
        "Only 25 edit forms rendered on first page",
    )
    check(
        b"1,000" in directory.data
        or b"1000 matching active students" in directory.data,
        "Full result count retained",
    )
    page2 = admin.get("/admin/students?page=2")
    check(b"26" in page2.data and directory.data != page2.data, "Second directory page")
    with closing(get_connection()) as db:
        last = db.execute(
            "SELECT admission_no FROM students ORDER BY student_id DESC LIMIT 1"
        ).fetchone()[0]
    result = admin.get("/admin/students", query_string={"q": last})
    check(
        last.encode() in result.data and b"1 matching active students" in result.data,
        "Search outside first page",
    )
    print(f"Student directory first page: {len(directory.data)} bytes, 25 edit forms")

    # Exercise write paths as well as page rendering.
    def admin_post(path, fields):
        fields = dict(fields, csrf_token=token(admin, path))
        return admin.post(path, data=fields)

    check(
        admin_post(
            "/admin/teachers",
            {
                "full_name": "Regression Teacher",
                "email": "regression@smartattend.demo",
                "employee_code": "REG-001",
                "password": "Regression-Test-2026!",
            },
        ).status_code
        == 302,
        "Create teacher",
    )
    with closing(get_connection()) as db:
        created = db.execute(
            "SELECT teacher_id FROM teachers WHERE employee_code='REG-001'"
        ).fetchone()
        check(created is not None, "New teacher persisted")
        created_id = created[0]
        class_id = db.execute(
            "SELECT class_id FROM classes ORDER BY class_id LIMIT 1"
        ).fetchone()[0]
    check(
        admin_post(
            "/admin/assignments",
            {"action": "add_subject", "subject_name": "Regression subject"},
        ).status_code
        == 302,
        "Add subject",
    )
    with closing(get_connection()) as db:
        subject_id = db.execute(
            "SELECT subject_id FROM subjects WHERE subject_name='Regression subject'"
        ).fetchone()[0]
    check(
        admin_post(
            "/admin/assignments",
            {
                "action": "assign",
                "teacher_id": created_id,
                "class_id": class_id,
                "subject_id": subject_id,
            },
        ).status_code
        == 302,
        "Assign new teacher",
    )
    with closing(get_connection()) as db:
        assignment_id = db.execute(
            "SELECT assignment_id FROM teacher_assignments WHERE teacher_id=?",
            (created_id,),
        ).fetchone()[0]
    check(
        admin.post(
            f"/admin/assignments/{assignment_id}/delete",
            data={"csrf_token": token(admin, "/admin/assignments")},
        ).status_code
        == 302,
        "Remove assignment safely",
    )
    with closing(get_connection()) as db:
        check(
            db.execute(
                "SELECT is_active FROM teacher_assignments WHERE assignment_id=?",
                (assignment_id,),
            ).fetchone()[0]
            == 0,
            "Assignment archived",
        )
    check(
        admin.post(
            "/admin/students/1/delete",
            data={"csrf_token": token(admin, "/admin/students")},
            headers={"Sec-Fetch-Site": "cross-site"},
        ).status_code
        == 403,
        "Cross-site fetch rejected despite valid token",
    )
    check(
        admin.get("/reports/student/999999999999999999999999").status_code == 400,
        "Oversized ID rejected",
    )
    # Generate timetable, confirm aggregate daily schedule uses three SQL reads.
    check(
        admin_post(
            "/admin/timetable", {"action": "generate", "valid_from": "2026-04-01"}
        ).status_code
        == 302,
        "Generate timetable",
    )
    with closing(get_connection()) as db:
        statements = []
        db.set_trace_callback(statements.append)
        slots, holiday = daily_schedule(db, 1, date(2026, 12, 21))
        db.set_trace_callback(None)
        check(len(slots) > 0 and not holiday, "Teacher schedule populated")
        check(len(statements) == 3, f"Schedule query count: {len(statements)}")
        print(
            f"Daily schedule: {len(statements)} SQL statements for {len(slots)} slots"
        )
    for fmt, magic in [("xlsx", b"PK"), ("pdf", b"%PDF")]:
        r = admin.get(
            "/reports/export/" + fmt + "?period=custom&start=2026-12-14&end=2026-12-18"
        )
        check(r.status_code == 200 and r.data.startswith(magic), fmt + " export")
    check(
        admin.post("/admin/students/1/delete").status_code == 403, "Admin deletion CSRF"
    )
    with closing(get_connection()) as db:
        check(
            db.execute("SELECT is_active FROM students WHERE student_id=1").fetchone()[
                0
            ]
            == 1,
            "Blocked deletion preserved data",
        )
        a = db.execute(
            "SELECT * FROM teacher_assignments WHERE teacher_id=1 AND is_active=1 ORDER BY assignment_id LIMIT 1"
        ).fetchone()
        b = db.execute(
            "SELECT * FROM teacher_assignments WHERE teacher_id<>1 AND class_id NOT IN (SELECT class_id FROM teacher_assignments WHERE teacher_id=1) AND class_id<>? AND is_active=1 LIMIT 1",
            (a["class_id"],),
        ).fetchone()
        own_students = [
            r[0]
            for r in db.execute(
                "SELECT student_id FROM students WHERE class_id=?", (a["class_id"],)
            )
        ]
        other_student = db.execute(
            "SELECT student_id FROM students WHERE class_id=?", (b["class_id"],)
        ).fetchone()[0]
    r = login(teacher, "teacher", "teacher01@smartattend.demo", "Teacher@123")
    check(r.status_code == 302 and r.location == "/teacher", "Teacher login")
    for path in [
        "/teacher",
        "/teacher/schedule",
        "/teacher/students",
        "/teacher/profile",
        "/account/password",
        f"/teacher/students/{a['assignment_id']}/{own_students[0]}",
        "/reports",
    ]:
        page(teacher, path)
    check(
        teacher.get("/admin/students").status_code == 403,
        "Teacher admin route rejected",
    )
    check(
        teacher.get(f"/teacher/attendance/{b['assignment_id']}").status_code == 403,
        "Other assignment rejected",
    )
    check(
        teacher.get(
            f"/teacher/students/{a['assignment_id']}/{other_student}"
        ).status_code
        == 403,
        "Cross-class student rejected",
    )
    check(
        teacher.get(
            f"/reports/student/{other_student}?class_id={b['class_id']}"
        ).status_code
        == 403,
        "Cross-class report rejected",
    )
    check(
        teacher.get(f"/reports/export/xlsx?class_id={b['class_id']}").status_code
        == 403,
        "Cross-class export rejected",
    )
    day = min(date.today(), date(2027, 3, 31)).isoformat()
    register = f"/teacher/attendance/{a['assignment_id']}?day={day}"
    page(teacher, register)
    t = token(teacher, register)
    version = re.search(
        rb'name="register_version" value="([^"]+)"', teacher.get(register).data
    )[1].decode()
    data = {f"s{sid}": "Present" for sid in own_students}
    data["csrf_token"] = t
    data["register_version"] = version
    data[f"s{other_student}"] = "Absent"
    # Separate Flask clients, simultaneous writes for different assignments.
    teacher_b = app.test_client()
    check(
        login(
            teacher_b,
            "teacher",
            f"teacher{b['teacher_id']:02d}@smartattend.demo",
            "Teacher@123",
        ).status_code
        == 302,
        "Second teacher signed in",
    )
    register_b = f"/teacher/attendance/{b['assignment_id']}?day={day}"
    response_b = page(teacher_b, register_b)
    with closing(get_connection()) as db:
        roster_b = [
            r[0]
            for r in db.execute(
                "SELECT student_id FROM students WHERE class_id=? AND is_active=1",
                (b["class_id"],),
            )
        ]
    data_b = {f"s{sid}": "Present" for sid in roster_b}
    data_b["csrf_token"] = token(teacher_b, register_b)
    data_b["register_version"] = re.search(
        rb'name="register_version" value="([^"]+)"', response_b.data
    )[1].decode()
    barrier = Barrier(2)

    def submit(client, url, payload):
        barrier.wait(timeout=15)
        return client.post(url, data=payload).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(submit, teacher, register, data)
        two = pool.submit(submit, teacher_b, register_b, data_b)
        check(
            one.result() == 302 and two.result() == 302, "Concurrent attendance writes"
        )
    with closing(get_connection()) as db:
        check(
            db.execute(
                "SELECT count(*) FROM attendance WHERE assignment_id=? AND attendance_date=?",
                (b["assignment_id"], day),
            ).fetchone()[0]
            == len(roster_b),
            "Concurrent second register saved",
        )

    check(
        teacher.post(register, data=data).status_code == 409,
        "Stale attendance version rejected",
    )
    with closing(get_connection()) as db:
        check(
            db.execute(
                "SELECT count(*) FROM attendance WHERE assignment_id=? AND attendance_date=?",
                (a["assignment_id"], day),
            ).fetchone()[0]
            == len(own_students),
            "Only permitted roster saved",
        )
        check(
            not db.execute(
                "SELECT 1 FROM attendance WHERE assignment_id=? AND student_id=?",
                (a["assignment_id"], other_student),
            ).fetchone(),
            "Injected outside student ignored",
        )
    note_url = f"/teacher/students/{a['assignment_id']}/{own_students[0]}"
    check(
        teacher.post(
            note_url,
            data={
                "csrf_token": token(teacher, note_url),
                "note": "<script>alert(1)</script>",
            },
        ).status_code
        == 302,
        "Note stored",
    )
    r = page(teacher, note_url)
    check(
        b"&lt;script&gt;alert(1)&lt;/script&gt;" in r.data
        and b"<script>alert(1)</script>" not in r.data,
        "Note escaped",
    )
    # Two real sessions, password change revokes both.
    second = app.test_client()
    check(
        login(
            second, "teacher", "teacher01@smartattend.demo", "Teacher@123"
        ).status_code
        == 302,
        "Second login",
    )
    password = "NewTeacher-Strong-2026!"
    check(
        teacher.post(
            "/account/password",
            data={
                "csrf_token": token(teacher, "/account/password"),
                "old": "Teacher@123",
                "new": password,
                "confirm": password,
            },
        ).status_code
        == 302,
        "Password change",
    )
    check(second.get("/teacher").status_code == 302, "Other session revoked")
    check(
        login(teacher, "teacher", "teacher01@smartattend.demo", password).status_code
        == 302,
        "New password accepted",
    )
    cookie_name = app.config["SESSION_COOKIE_NAME"]
    copied_cookie = teacher.get_cookie(cookie_name).value
    check(
        teacher.post(
            "/logout", data={"csrf_token": token(teacher, "/teacher")}
        ).status_code
        == 302,
        "Logout",
    )
    replay = app.test_client()
    replay.set_cookie(cookie_name, copied_cookie)
    check(replay.get("/teacher").status_code == 302, "Logged-out cookie rejected")
    check(
        login(teacher, "teacher", "teacher01@smartattend.demo", password).status_code
        == 302,
        "Teacher re-login",
    )
    check(
        admin.post(
            "/admin/teachers/1/delete",
            data={"csrf_token": token(admin, "/admin/teachers")},
        ).status_code
        == 302,
        "Deactivate teacher",
    )
    check(teacher.get("/teacher").status_code == 302, "Deactivated session rejected")
    # Impose idle expiry on admin in the isolated DB.
    with closing(get_connection()) as db, db:
        db.execute(
            "UPDATE web_sessions SET last_seen=? WHERE role='admin'",
            (int(time.time()) - 1900,),
        )
    check(admin.get("/admin").status_code == 302, "Idle session expired")
    # Account throttle.
    attacker = app.test_client()
    for _ in range(8):
        check(
            login(
                attacker, "teacher", "teacher99@smartattend.demo", "wrong"
            ).status_code
            == 200,
            "Failed login before limit",
        )
    check(
        login(attacker, "teacher", "teacher99@smartattend.demo", "wrong").status_code
        == 429,
        "Throttle",
    )
    check(
        login(admin, "admin", "admin", "Admin@123").status_code == 302, "Admin re-login"
    )
    p = admin.post(
        "/admin/promote",
        data={
            "csrf_token": token(admin, "/admin/promote"),
            "action": "preview",
            "copy": "1",
            "retain": "",
        },
    )
    check(
        p.status_code == 200 and b"Confirm entire year-end operation" in p.data,
        "Promotion preview",
    )
    digest = re.search(rb'name="digest" value="([^"]+)"', p.data)[1].decode()
    with closing(get_connection()) as db:
        before = db.execute("SELECT count(*) FROM attendance").fetchone()[0]
    rejected = admin.post(
        "/admin/promote",
        data={
            "csrf_token": token(admin, "/admin/promote"),
            "action": "apply",
            "copy": "1",
            "retain": "",
            "digest": digest,
            "confirm": "2027-2028",
            "early": "1",
        },
    )
    check(rejected.status_code == 302, "Promotion without reauthentication rejected")
    with closing(get_connection()) as db:
        check(
            db.execute(
                "SELECT value FROM school_settings WHERE key='current_year'"
            ).fetchone()[0]
            == "2026-2027",
            "Unauthorized promotion did not mutate year",
        )
    p = admin.post(
        "/admin/promote",
        data={
            "csrf_token": token(admin, "/admin/promote"),
            "action": "apply",
            "copy": "1",
            "retain": "",
            "digest": digest,
            "confirm": "2027-2028",
            "early": "1",
            "admin_password": "Admin@123",
        },
    )
    check(p.status_code == 302, "Promotion commit")
    with closing(get_connection()) as db:
        check(
            db.execute(
                "SELECT value FROM school_settings WHERE key='current_year'"
            ).fetchone()[0]
            == "2027-2028",
            "Academic year advanced",
        )
        check(
            db.execute("SELECT count(*) FROM students WHERE is_active=1").fetchone()[0]
            == 750,
            "Grade 12 graduation retained history",
        )
        check(
            db.execute("SELECT count(*) FROM attendance").fetchone()[0] == before,
            "Historical attendance preserved",
        )
        check(
            db.execute("SELECT count(*) FROM students").fetchone()[0] == 1000,
            "Record count preserved",
        )
        check(
            not db.execute("PRAGMA foreign_key_check").fetchone(),
            "Foreign key integrity",
        )
    # A consistent WAL snapshot can be opened and searched independently.
    from database import DATABASE_PATH
    import sqlite3

    snapshot = DATABASE_PATH.parent / "regression-backup.db"
    backup_file(snapshot)
    with closing(sqlite3.connect(snapshot)) as db:
        check(
            db.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
            "Backup integrity",
        )
        check(
            db.execute("SELECT count(*) FROM students").fetchone()[0] == 1000,
            "Backup data",
        )
    # Explicit deployment mode: real HTTPS, secure cookie, and no public default login.
    from app import create_app
    import secrets

    os.environ.update(
        SMARTATTEND_HTTPS="1",
        SMARTATTEND_SECRET_KEY=secrets.token_hex(32),
        SMARTATTEND_TRUSTED_HOSTS="localhost",
    )
    secure_app = create_app()
    secure = secure_app.test_client()
    check(secure.get("/login").status_code == 400, "Plain HTTP rejected in HTTPS mode")

    def secure_login(password):
        r = secure.get("/login", base_url="https://localhost")
        csrf = re.search(rb'name="csrf_token" value="([^"]+)"', r.data)[1].decode()
        return secure.post(
            "/login",
            base_url="https://localhost",
            data={
                "role": "admin",
                "identity": "admin",
                "password": password,
                "csrf_token": csrf,
            },
        )

    r = secure_login("Admin@123")
    check(
        r.status_code == 200 and b"Invalid username/email or password." in r.data,
        "Shared demo credentials blocked in HTTPS mode",
    )
    check(
        admin.post(
            "/account/password",
            data={
                "csrf_token": token(admin, "/account/password"),
                "old": "Admin@123",
                "new": "Unique-Admin-Password-26!",
                "confirm": "Unique-Admin-Password-26!",
            },
        ).status_code
        == 302,
        "Rotate admin password",
    )
    response = secure_login("Unique-Admin-Password-26!")
    check(response.status_code == 302, "Rotated credential accepted over HTTPS")
    check(
        "__Host-smartattend_session=" in response.headers.get("Set-Cookie", "")
        and "Secure" in response.headers.get("Set-Cookie", ""),
        "Secure host-only session cookie",
    )
    check(
        "max-age=" in response.headers.get("Strict-Transport-Security", ""),
        "HSTS configured",
    )
    check(
        secure.get("/admin", base_url="https://localhost").status_code == 200,
        "HTTPS session works",
    )
    print(f"PASS: {checks} checks; database was temporary.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--isolated"]:
        # The worker is launched only within the private test directory.
        if not Path(__file__).resolve().parent.name.startswith("smartattend-tests-"):
            raise SystemExit("Do not run the isolated worker in your live project.")
        run_checks()
    else:
        run_isolated()
