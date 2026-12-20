# Data model

The complete base DDL is in `schema.sql`; academic operations tables are in `academic.py`; security tables are in `security.py`. `database.py` adds indexes on startup without reseeding or rewriting attendance.

## Relationship diagram (simplified)

```mermaid
erDiagram
    CLASSES ||--o{ STUDENTS : current_enrollment
    TEACHERS ||--o{ TEACHER_ASSIGNMENTS : teaches
    CLASSES ||--o{ TEACHER_ASSIGNMENTS : receives
    SUBJECTS ||--o{ TEACHER_ASSIGNMENTS : subject
    TEACHER_ASSIGNMENTS ||--o{ ATTENDANCE : records
    STUDENTS ||--o{ ATTENDANCE : student
    TEACHER_ASSIGNMENTS ||--o{ TIMETABLE_SLOTS : scheduled
    STUDENTS ||--o{ STUDENT_LEAVE : approved
    ADMIN_USERS ||--o{ STUDENT_LEAVE : approves
    TEACHER_ASSIGNMENTS ||--o{ CORRECTION_REQUESTS : register
    TEACHERS ||--o{ CORRECTION_REQUESTS : requests
    CORRECTION_REQUESTS ||--o{ CORRECTION_ITEMS : includes
    STUDENTS ||--o{ CORRECTION_ITEMS : changed
    TEACHER_ASSIGNMENTS ||--o{ ATTENDANCE_CHANGES : audited
    STUDENTS ||--o{ ATTENDANCE_CHANGES : changed
    TEACHER_ASSIGNMENTS ||--o{ TEACHER_NOTES : context
    TEACHERS ||--o{ TEACHER_NOTES : author
    STUDENTS ||--o{ TEACHER_NOTES : student
    STUDENTS ||--o{ ENROLLMENT_HISTORY : snapshots
    CLASSES ||--o{ ENROLLMENT_HISTORY : class
    ADMIN_USERS ||--o{ PROMOTION_BATCHES : initiates
    PROMOTION_BATCHES ||--o{ PROMOTION_ITEMS : details
    STUDENTS ||--o{ PROMOTION_ITEMS : placement
```

## Data dictionary

| Table | Primary key | Purpose / significant fields |
|---|---|---|
| classes | class_id | grade, section; unique grade/section |
| subjects | subject_id | unique subject_name |
| teachers | teacher_id | employee_code, full_name, email, password_hash, is_active |
| students | student_id | admission_no, roll_no, full_name, gender, class_id, is_active |
| teacher_assignments | assignment_id | teacher_id, class_id, subject_id, academic_year, is_active |
| attendance | attendance_id | student_id, assignment_id, attendance_date, status, marked_at |
| admin_users | admin_id | username, password_hash, full_name, is_active |
| school_settings | key | active year, corrections window, alert threshold |
| timetable_slots | slot_id | assignment, weekday, start/end time, effective dates |
| school_holidays | holiday_date | holiday title |
| student_leave | leave_id | student, year, dates, reason, approving admin, active flag |
| teacher_notes | note_id | teacher, assignment, student, note, timestamp |
| correction_requests | request_id | teacher, assignment, date, reason, state, reviewer |
| correction_items | request_id + student_id | old/new attendance status |
| attendance_changes | change_id | assignment/student/date, old/new state, actor, timestamp |
| enrollment_history | student_id + academic_year | historical class, roll and active state |
| promotion_batches | batch_id | source/target year, admin, counts |
| promotion_items | batch_id + student_id | old/new class and roll, action |
| web_sessions | token_hash | role, user ID, credential fingerprint, created/last seen |
| login_attempts | rate_key | hashed scope key, attempt count, time window |

Web sessions use a role and user ID to identify one of two account types; this is an application-enforced polymorphic relationship, not a foreign key to both tables. Holidays and settings are standalone tables.

## Integrity and business logic

- A student's admission number is unique; roll is unique within class.
- Only one active teacher assignment per class/subject/academic year is allowed by a partial unique index.
- Inactive assignments retain attendance. Students are soft-deactivated instead of deleted.
- One attendance row per student, assignment, date. Status: Present, Absent, Late or Excused.
- Attendance rate = 100 × (Present + Late) / (Present + Late + Absent). If denominator is zero, rate is not available. Excused and unrecorded periods are not counted as eligible.
- Reports include historical assignment class; enrollment history keeps the old placement snapshot.
- An attendance register is identified by assignment and date; teachers must own the active assignment, and the student must be active in that class.
- SQLite foreign keys are enabled on every connection. Values are bound by placeholders; dynamic IN placeholders use only server-computed list lengths.

## Synthetic seed

| Entity | Count |
|---|---:|
| Classes | 20 |
| Subjects | 12 |
| Teachers | 40 |
| Students | 1,000 |
| Assignments | 100 |
| Attendance rows | 25,000 |

The sample names are fictional Indian names. The five attendance dates are 14–18 December 2026. No actual student database belongs in the repository.
