import random
import hashlib
import secrets
from datetime import date, timedelta
from database import get_connection, initialize_database, DATABASE_PATH
from academic import migrate
from contextlib import closing

random.seed(42)


def hash_password(password):
    salt = secrets.token_bytes(16)
    rounds = 310000
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)
    return f"pbkdf2_sha256${rounds}${salt.hex()}${digest.hex()}"


TEACHER_NAMES = [
    "Neha Sharma",
    "Rajesh Verma",
    "Priya Singh",
    "Amit Mishra",
    "Pooja Gupta",
    "Anjali Tiwari",
    "Sandeep Yadav",
    "Kavita Srivastava",
    "Rohit Agarwal",
    "Sunita Tripathi",
    "Vivek Pandey",
    "Meena Saxena",
    "Arun Chaturvedi",
    "Shalini Dubey",
    "Manoj Shukla",
    "Ritu Joshi",
    "Deepak Singh",
    "Nidhi Kapoor",
    "Ashish Kumar",
    "Swati Mishra",
    "Vikas Chauhan",
    "Rekha Patel",
    "Gaurav Malhotra",
    "Seema Rai",
    "Nitin Mathur",
    "Divya Bansal",
    "Prakash Tiwari",
    "Asha Verma",
    "Kunal Srivastava",
    "Preeti Sharma",
    "Harish Gupta",
    "Komal Yadav",
    "Abhishek Pandey",
    "Rashmi Jaiswal",
    "Mohan Lal",
    "Sakshi Agarwal",
    "Rakesh Sinha",
    "Ishita Mishra",
    "Vandana Shukla",
    "Tarun Saxena",
]
FIRST_NAMES = [
    "Aarav",
    "Vivaan",
    "Aditya",
    "Arjun",
    "Sai",
    "Reyansh",
    "Ayaan",
    "Krishna",
    "Ishaan",
    "Shaurya",
    "Atharv",
    "Rudra",
    "Kabir",
    "Ananya",
    "Aadhya",
    "Saanvi",
    "Diya",
    "Myra",
    "Aarohi",
    "Anika",
    "Kavya",
    "Ira",
    "Pari",
    "Riya",
    "Avni",
    "Meera",
    "Siya",
    "Navya",
    "Tanya",
    "Prisha",
    "Rohan",
    "Rahul",
    "Kartik",
    "Varun",
    "Naman",
    "Yash",
    "Simran",
    "Sneha",
    "Pihu",
    "Khushi",
    "Tanvi",
    "Aditi",
    "Ishita",
    "Muskan",
    "Nisha",
    "Harsh",
    "Dev",
    "Manav",
    "Sakshi",
    "Palak",
]
SURNAMES = [
    "Sharma",
    "Verma",
    "Singh",
    "Mishra",
    "Gupta",
    "Tiwari",
    "Yadav",
    "Srivastava",
    "Agarwal",
    "Tripathi",
    "Pandey",
    "Dubey",
    "Shukla",
    "Joshi",
    "Saxena",
    "Chauhan",
    "Jaiswal",
    "Rai",
    "Mathur",
    "Sinha",
    "Kapoor",
    "Bansal",
    "Chaturvedi",
    "Patel",
    "Malhotra",
]
GIRL_NAMES = set(
    FIRST_NAMES[13:30]
    + FIRST_NAMES[36:45]
    + ["Aditi", "Ishita", "Muskan", "Nisha", "Sakshi", "Palak"]
)
GRADE_SUBJECTS = {
    9: ["English", "Hindi", "Mathematics", "Science", "Social Science"],
    10: ["English", "Hindi", "Mathematics", "Science", "Social Science"],
    11: ["English", "Mathematics", "Physics", "Chemistry", "Computer Science"],
    12: ["English", "Mathematics", "Physics", "Chemistry", "Biology"],
}
SUBJECTS = [
    "English",
    "Hindi",
    "Mathematics",
    "Physics",
    "Chemistry",
    "Biology",
    "Computer Science",
    "History",
    "Geography",
    "Economics",
    "Science",
    "Social Science",
]


def main():
    if DATABASE_PATH.exists():
        raise SystemExit(
            "Refusing to seed an existing database. Use a new project folder for sample data."
        )
    initialize_database()
    with closing(get_connection()) as con, con:
        con.executemany(
            "INSERT INTO classes(grade,section) VALUES(?,?)",
            [(g, s) for g in range(9, 13) for s in "ABCDE"],
        )
        con.executemany(
            "INSERT INTO subjects(subject_name) VALUES(?)", [(s,) for s in SUBJECTS]
        )
        classes = con.execute("SELECT * FROM classes ORDER BY grade,section").fetchall()
        subject_ids = {
            r["subject_name"]: r["subject_id"]
            for r in con.execute("SELECT * FROM subjects")
        }
        con.executemany(
            """INSERT INTO teachers(employee_code,full_name,email,password_hash)
          VALUES(?,?,?,?)""",
            [
                (
                    f"TCH{i:03d}",
                    n,
                    f"teacher{i:02d}@smartattend.demo",
                    hash_password("Teacher@123"),
                )
                for i, n in enumerate(TEACHER_NAMES, 1)
            ],
        )
        teacher_ids = [
            r[0]
            for r in con.execute("SELECT teacher_id FROM teachers ORDER BY teacher_id")
        ]
        student_rows = []
        for c in classes:
            for roll in range(1, 51):
                first = random.choice(FIRST_NAMES)
                surname = random.choice(SURNAMES)
                gender = "Female" if first in GIRL_NAMES else "Male"
                student_rows.append(
                    (
                        f"SVM{c['grade']}{c['section']}{roll:03d}",
                        roll,
                        f"{first} {surname}",
                        gender,
                        c["class_id"],
                    )
                )
        con.executemany(
            """INSERT INTO students(admission_no,roll_no,full_name,gender,class_id)
          VALUES(?,?,?,?,?)""",
            student_rows,
        )
        assignment_rows = []
        n = 0
        for c in classes:
            for subject in GRADE_SUBJECTS[c["grade"]]:
                assignment_rows.append(
                    (
                        teacher_ids[n % 40],
                        c["class_id"],
                        subject_ids[subject],
                        "2026-2027",
                    )
                )
                n += 1
        con.executemany(
            """INSERT INTO teacher_assignments
          (teacher_id,class_id,subject_id,academic_year) VALUES(?,?,?,?)""",
            assignment_rows,
        )
        assignments = con.execute(
            "SELECT assignment_id,class_id FROM teacher_assignments"
        ).fetchall()
        attendance_rows = []
        for offset in range(5):
            d = (date(2026, 12, 14) + timedelta(days=offset)).isoformat()
            for a in assignments:
                students = con.execute(
                    "SELECT student_id FROM students WHERE class_id=?", (a["class_id"],)
                ).fetchall()
                for st in students:
                    r = random.random()
                    status = (
                        "Present" if r < 0.88 else ("Absent" if r < 0.98 else "Late")
                    )
                    attendance_rows.append(
                        (st["student_id"], a["assignment_id"], d, status)
                    )
        con.executemany(
            """INSERT INTO attendance(student_id,assignment_id,attendance_date,status)
          VALUES(?,?,?,?)""",
            attendance_rows,
        )
        con.execute(
            """INSERT INTO admin_users(username,password_hash,full_name)
          VALUES(?,?,?)""",
            ("admin", hash_password("Admin@123"), "School Administrator"),
        )
        con.commit()
        for table in [
            "classes",
            "subjects",
            "teachers",
            "students",
            "teacher_assignments",
            "attendance",
            "admin_users",
        ]:
            print(
                f"{table}: {con.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]}"
            )
        print("Demo admin: admin / Admin@123")
        print("Demo teacher: teacher01@smartattend.demo / Teacher@123")

    migrate()


if __name__ == "__main__":
    main()
