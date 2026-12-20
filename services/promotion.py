"""Atomic academic year rollover."""

from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
import json
from flask import session
from academic import bounds, current_year
from services.attendance import assignment_rows, add_slot


def promotion_plan(db, retain, copied):
    year = current_year(db)
    last = int(year.split("-")[1])
    target = f"{last}-{last + 1}"
    if db.execute(
        "SELECT 1 FROM promotion_batches WHERE from_year=?", (year,)
    ).fetchone():
        raise ValueError("This session has already been promoted.")
    if db.execute(
        "SELECT 1 FROM correction_requests WHERE status='Pending'"
    ).fetchone():
        raise ValueError(
            "Review all pending correction requests before closing the year."
        )
    if db.execute(
        "SELECT 1 FROM teacher_assignments WHERE academic_year=?", (target,)
    ).fetchone():
        raise ValueError(
            "The target year already has assignments. Resolve them before rollover."
        )
    if db.execute(
        "SELECT 1 FROM enrollment_history WHERE academic_year=?", (year,)
    ).fetchone():
        raise ValueError("A year-end snapshot already exists for this year.")
    students = [
        dict(s)
        for s in db.execute("""SELECT st.*,c.grade,c.section FROM students st JOIN classes c USING(class_id)
         ORDER BY c.grade,c.section,st.roll_no,st.student_id""")
    ]
    active = [s for s in students if s["is_active"]]
    if not active:
        raise ValueError("There are no active students to promote.")
    missing = retain - {s["admission_no"].upper() for s in active}
    if missing:
        raise ValueError(
            "Unknown or inactive admission numbers: " + ", ".join(sorted(missing)[:12])
        )
    classes = {
        (c["grade"], c["section"]): c["class_id"]
        for c in db.execute("SELECT * FROM classes")
    }
    occupied = defaultdict(set)
    plan = []
    for s in students:
        if not s["is_active"]:
            occupied[s["class_id"]].add(s["roll_no"])
            continue
        action = (
            "retain"
            if s["admission_no"].upper() in retain
            else ("graduate" if s["grade"] == 12 else "promote")
        )
        dest = (
            s["class_id"]
            if action != "promote"
            else classes.get((s["grade"] + 1, s["section"]))
        )
        if dest is None:
            raise ValueError(
                f"Missing destination class {s['grade'] + 1}-{s['section']}."
            )
        if action != "promote":
            occupied[dest].add(s["roll_no"])
        plan.append(
            dict(
                id=s["student_id"],
                name=s["full_name"],
                admission=s["admission_no"],
                old_class=s["class_id"],
                old_roll=s["roll_no"],
                new_class=dest,
                new_roll=s["roll_no"] if action != "promote" else None,
                old_label=f"{s['grade']}-{s['section']}",
                new_label=f"{s['grade'] + 1}-{s['section']}"
                if action == "promote"
                else (
                    f"{s['grade']}-{s['section']}"
                    if action == "retain"
                    else "Graduated"
                ),
                action=action,
            )
        )
    for p in plan:
        if p["action"] == "promote":
            used = occupied[p["new_class"]]
            roll = 1
            while roll in used:
                roll += 1
            p["new_roll"] = roll
            used.add(roll)
    assignments = assignment_rows(db) if copied else []
    # Include the exact assignments and open timetable slots so preview becomes stale if changed.
    slots = []
    if copied:
        for a in assignments:
            slots.extend(
                dict(s)
                for s in db.execute(
                    "SELECT * FROM timetable_slots WHERE assignment_id=? AND valid_until IS NULL ORDER BY slot_id",
                    (a["assignment_id"],),
                )
            )
    # Include all occupied rolls and active flags, so a stale preview cannot overwrite later changes.
    fingerprint = sha256(
        json.dumps(
            [
                year,
                target,
                plan,
                [
                    (s["student_id"], s["class_id"], s["roll_no"], s["is_active"])
                    for s in students
                ],
                [dict(a) for a in assignments],
                slots,
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return year, target, plan, assignments, slots, fingerprint


def perform_promotion(db, year, target, plan, assignments, slots):
    counts = Counter(p["action"] for p in plan)
    db.execute(
        """INSERT INTO enrollment_history(student_id,academic_year,class_id,roll_no,was_active)
       SELECT student_id,?,class_id,roll_no,is_active FROM students""",
        (year,),
    )
    batch = db.execute(
        """INSERT INTO promotion_batches(from_year,to_year,admin_id,promoted,retained,graduated,copied_assignments)
       VALUES(?,?,?,?,?,?,?)""",
        (
            year,
            target,
            session["user_id"],
            counts["promote"],
            counts["retain"],
            counts["graduate"],
            len(assignments),
        ),
    ).lastrowid
    db.executemany(
        """INSERT INTO promotion_items(batch_id,student_id,from_class,from_roll,to_class,to_roll,action)
        VALUES(?,?,?,?,?,?,?)""",
        [
            (
                batch,
                p["id"],
                p["old_class"],
                p["old_roll"],
                p["new_class"],
                p["new_roll"],
                p["action"],
            )
            for p in plan
        ],
    )
    # Temporarily move roll numbers above all existing values to avoid the class/roll UNIQUE constraint.
    high = db.execute("SELECT COALESCE(MAX(roll_no),0) FROM students").fetchone()[0]
    movers = [p for p in plan if p["action"] == "promote"]
    if high + len(movers) > 2**63 - 1:
        raise ValueError("Roll numbers exceed SQLite integer range.")
    db.executemany(
        "UPDATE students SET roll_no=? WHERE student_id=?",
        [(high + i, p["id"]) for i, p in enumerate(movers, 1)],
    )
    db.executemany(
        "UPDATE students SET class_id=?,roll_no=? WHERE student_id=?",
        [(p["new_class"], p["new_roll"], p["id"]) for p in movers],
    )
    db.executemany(
        "UPDATE students SET is_active=0 WHERE student_id=?",
        [(p["id"],) for p in plan if p["action"] == "graduate"],
    )
    db.execute(
        "UPDATE teacher_assignments SET is_active=0 WHERE academic_year=? AND is_active=1",
        (year,),
    )
    db.execute("UPDATE school_settings SET value=? WHERE key='current_year'", (target,))
    assignment_map = {}
    for a in assignments:
        assignment_map[a["assignment_id"]] = db.execute(
            """INSERT INTO teacher_assignments(teacher_id,class_id,subject_id,academic_year,is_active)
          VALUES(?,?,?,?,1)""",
            (a["teacher_id"], a["class_id"], a["subject_id"], target),
        ).lastrowid
    new_start = bounds(target)[0].isoformat()
    for s in slots:
        if s["assignment_id"] in assignment_map:
            add_slot(
                db,
                assignment_map[s["assignment_id"]],
                s["weekday"],
                s["starts_at"],
                s["ends_at"],
                date.fromisoformat(new_start),
            )
    return counts
