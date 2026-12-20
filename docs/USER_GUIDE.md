# User guide

## Administrator

1. Sign in and open **Students** to create, search, filter by class, edit or deactivate enrollment records. The directory loads 25 matching rows per page; use Search, Clear and Previous/Next.
2. In **Teachers**, create staff accounts with unique passwords of at least 12 characters. Deactivation revokes the account's sessions.
3. In **Classes & assignments**, add a class or subject and assign an active teacher. Removing an assignment archives it instead of deleting attendance.
4. Use **School operations** for weekly timetable, holidays, approved leave, corrections, and CSV import.
5. Review **Change history** for attendance edits and administrative approvals.
6. In **Reports**, select date/class/subject/year, search, threshold and optionally shortage-only. Export authorized results as Excel or PDF.
7. **Year-end promotion:** review the preview, retain exceptions, decide whether to copy assignments, type the new academic year, confirm your current password and acknowledge early rollover if needed. Make a backup before applying.
8. Use **Reactivation** for inactive records; graduated/inactive students can be placed in an available class and roll.

## Teacher

1. Sign in with your assigned email/password. The dashboard displays only your active class-subject assignments for the current academic year.
2. Open a register, select date, mark status for each student, then save. Approved leave defaults unmarked records to Excused; a holiday register is closed.
3. If another tab changed the register or roster, reload after the stale-register error before trying again.
4. Existing attendance older than the correction window needs an administrator-approved correction request. Provide the correction reason.
5. View timetable and reminders, review student alerts, add private notes for your students and download filtered reports.
6. Change password from profile. All active sessions end after a password change.

## Maintenance

Run maintenance only from the project root and stop Flask before a restore.

```bash
python maintenance.py backup
python maintenance.py restore /path/to/trusted-backup.db --confirm
python reset_password.py admin admin
python reset_password.py teacher teacher01@smartattend.demo
```

Passwords are prompted without echo. Restore keeps a rollback copy and clears restored sessions. Keep backups on private, encrypted storage; never restore untrusted SQLite files. Do not run seed.py against an existing database.
