# SmartAttend

SmartAttend is a subject-wise school attendance management application. It separates administrative school operations from a teacher's class-specific workflow, with server-side access controls and a SQLite database.

Built with **Python, Flask, SQLite, HTML, CSS, and JavaScript**.

## Features

| Administrator | Teacher |
|---|---|
| Manage students, classes, subjects and teachers | View assigned classes and subjects |
| Assign teachers and set academic-year policies | Mark subject attendance and review past registers |
| Manage timetables, holidays and approved leave | See upcoming lessons and missed-register reminders |
| Review attendance corrections and audit history | Submit corrections for locked registers |
| Bulk import, reactivation and year-end promotion | View alerts, individual student history and private notes |
| School-wide filtered reports and exports | Reports and downloads limited to active assignments |

Asterfield Senior Secondary School is a fictional school. All seeded people and attendance records are synthetic.

## Quick start

Requires Python 3.12 or later (the regression suite was executed with Python 3.12). Use a local writable filesystem.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python seed.py
python app.py
```

On Windows, activate with `.venv\Scripts\activate` instead. Open <http://127.0.0.1:5000>.

**Only run `seed.py` when setting up a fresh sample database.** It refuses to overwrite an existing one. For an upgrade of a working installation, use the release installer, preserve `data/smartattend.db`, install dependencies, and start the app.

| Local sample account | Identity | Password |
|---|---|---|
| Administrator | admin | Admin@123 |
| Teacher | teacher01@smartattend.demo | Teacher@123 |

These are intentionally known sample credentials for an offline demonstration. They are rejected in HTTPS deployment mode. Never reuse them for real school accounts. A local administrator can set unique credentials with `reset_password.py`.

The sample dataset contains 1,000 students, 40 teachers, 20 classes, 12 subjects, 100 assignments and 25,000 attendance entries. The sample academic year and historical records are fixed to 2026–2027 for reproducible demonstrations; use report date filters around 14–18 December 2026 to see the original sample records. The application supports yearly rollover.

## Architecture

```mermaid
flowchart LR
    B[Browser: HTML, CSS, JavaScript] --> F[Flask application factory]
    F --> S[Session, CSRF and authorization checks]
    S --> R[Role-specific Blueprints]
    R --> V[Validation and business services]
    V --> D[(SQLite database)]
    R --> T[Jinja templates]
    V --> E[Excel and PDF generation]
    T --> B
    E --> B
```

```text
SmartAttend/
├── app.py                 # App factory, routes, error handling
├── routes/
│   ├── auth.py            # Sign-in, sign-out, password changes
│   ├── admin.py           # Directory and assignment management
│   ├── teacher.py         # Teacher dashboard, attendance, student notes
│   ├── school.py          # Timetable, leave, corrections, promotion, import
│   └── reports.py         # Reports and export endpoints
├── services/
│   ├── attendance.py      # Roster, schedules, alerts, atomic attendance
│   ├── promotion.py       # Academic-year rollover
│   ├── reporting.py       # Shared authorization and report dataset
│   └── exports.py         # Excel/PDF generation
├── database.py            # Connections, WAL, additive indexes
├── academic.py            # Academic schema, dates, historical roster, backups
├── security.py            # Passwords, sessions, CSRF, login rate limits
├── validation.py          # Shared form parsing
├── schema.sql             # Base relational schema
├── seed.py                # Synthetic dataset generator
├── reset_password.py      # Offline credential recovery
├── maintenance.py         # Backup and restore
├── templates/             # Server-rendered pages
├── static/                # CSS and JavaScript
├── docs/                  # Architecture, schema, user guide, security, testing
├── test_smartattend.py     # Isolated regression suite
├── requirements.txt       # Runtime dependencies
├── requirements-lock.txt  # Audited tested versions
├── requirements-dev.txt   # Development tools
└── .github/workflows/ci.yml
```

## Performance and reliability

- Server-side student directory pagination renders 25 student rows per request instead of all 1,000.
- Schedule counts and previous-assignment status are calculated in one query rather than querying each roster separately.
- Attendance writes and promotion updates are batched.
- Indexed common class, assignment, attendance history, email and session queries.
- SQLite WAL permits overlapping reads and serialized writes on one machine.
- Attendance register versions reject stale saves; year-end promotion is transactional and requires administrator password confirmation.
- Reports and exports have bounded result sizes. Narrow filters if a report is too large.

## Developer checks

```bash
python -m pip install -r requirements-dev.txt
ruff check .
ruff format --check .
python test_smartattend.py
pip-audit -r requirements-lock.txt
```

The automated tests operate on a new disposable project and **never touch the live school database**. The repository includes GitHub Actions configuration for CI, but no remote repository is created by this package.

## Documentation

- [Architecture and request flow](docs/ARCHITECTURE.md)
- [Database model and data dictionary](docs/DATABASE.md)
- [User guide](docs/USER_GUIDE.md)
- [Security controls and deployment requirements](docs/SECURITY.md)
- [Testing, optimisation evidence and limitations](docs/TESTING.md)
- [GitHub publishing checklist](docs/GITHUB.md)

## Security and deployment

Local execution intentionally listens only on loopback and disables debug mode. The application's HTTPS mode enforces HTTPS scheme, trusted hosts, Secure host-only cookies, an external secret and the rejection of known shared sample passwords.

Do not expose the development server or school database to the internet. See [SECURITY.md](docs/SECURITY.md) for the remaining server, credential, privacy and operational prerequisites. SmartAttend has been security-hardened and regression-tested, but no software can be guaranteed completely secure; this is not an independent penetration test or production certification.

## Project status

The application is ready for local portfolio demonstrations and source review. Public deployment is a separate step. Add screenshots of your own running application before publishing the repository.
