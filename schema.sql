PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS classes (
 class_id INTEGER PRIMARY KEY AUTOINCREMENT,
 grade INTEGER NOT NULL CHECK (grade BETWEEN 9 AND 12),
 section TEXT NOT NULL CHECK (section IN ('A','B','C','D','E')),
 UNIQUE(grade, section)
);
CREATE TABLE IF NOT EXISTS subjects (
 subject_id INTEGER PRIMARY KEY AUTOINCREMENT,
 subject_name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS teachers (
 teacher_id INTEGER PRIMARY KEY AUTOINCREMENT,
 employee_code TEXT NOT NULL UNIQUE,
 full_name TEXT NOT NULL,
 email TEXT NOT NULL UNIQUE,
 password_hash TEXT NOT NULL,
 is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))
);
CREATE TABLE IF NOT EXISTS students (
 student_id INTEGER PRIMARY KEY AUTOINCREMENT,
 admission_no TEXT NOT NULL UNIQUE,
 roll_no INTEGER NOT NULL,
 full_name TEXT NOT NULL,
 gender TEXT NOT NULL CHECK(gender IN ('Female','Male')),
 class_id INTEGER NOT NULL REFERENCES classes(class_id),
 is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
 UNIQUE(class_id, roll_no)
);
CREATE TABLE IF NOT EXISTS teacher_assignments (
 assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
 teacher_id INTEGER NOT NULL REFERENCES teachers(teacher_id),
 class_id INTEGER NOT NULL REFERENCES classes(class_id),
 subject_id INTEGER NOT NULL REFERENCES subjects(subject_id),
 academic_year TEXT NOT NULL DEFAULT '2026-2027',
 is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))
);
CREATE TABLE IF NOT EXISTS attendance (
 attendance_id INTEGER PRIMARY KEY AUTOINCREMENT,
 student_id INTEGER NOT NULL REFERENCES students(student_id),
 assignment_id INTEGER NOT NULL REFERENCES teacher_assignments(assignment_id),
 attendance_date TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('Present','Absent','Late','Excused')),
 marked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(student_id, assignment_id, attendance_date)
);
CREATE TABLE IF NOT EXISTS admin_users (
 admin_id INTEGER PRIMARY KEY AUTOINCREMENT,
 username TEXT NOT NULL UNIQUE,
 password_hash TEXT NOT NULL,
 full_name TEXT NOT NULL,
 is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))
);
CREATE INDEX IF NOT EXISTS idx_students_class ON students(class_id);
CREATE INDEX IF NOT EXISTS idx_assignments_teacher ON teacher_assignments(teacher_id);
CREATE INDEX IF NOT EXISTS idx_attendance_date ON attendance(attendance_date);
CREATE INDEX IF NOT EXISTS idx_attendance_student ON attendance(student_id);
CREATE INDEX IF NOT EXISTS idx_attendance_assignment_date ON attendance(assignment_id, attendance_date);

CREATE UNIQUE INDEX IF NOT EXISTS unique_active_class_subject ON teacher_assignments(class_id,subject_id,academic_year) WHERE is_active=1;
CREATE UNIQUE INDEX IF NOT EXISTS unique_active_teacher_assignment ON teacher_assignments(teacher_id,class_id,subject_id,academic_year) WHERE is_active=1;
