# Architecture and request flow

## Goals

SmartAttend supports a school with roughly 1,000 students and 40 teachers. The core security requirement is object-level authorization: a teacher can only mark or read attendance for currently assigned class/subject combinations. The administrator can manage school-wide records and historical data.

## Layers

| Layer | Responsibilities |
|---|---|
| Browser | Forms, filters, date selection, accessible controls, local status totals; never makes authorization decisions |
| App factory | Configures security, prepares database indexes, registers Blueprints and error handlers |
| Security | Validates session against server-side records, active account and credential hash; checks CSRF on mutations; throttles credentials |
| Blueprints | Validate request inputs, require role, invoke services, render templates or redirect |
| Business services | Enforce assignment ownership, roster, academic year and correction rules; compute statistics; execute atomic promotions |
| SQLite | Foreign keys, uniqueness, status constraints, transactional changes, durable history and snapshots |
| Exports | Derive the same authorized report dataset as on-screen reports; build literal-text Excel and escaped PDF content |

## Login sequence

```mermaid
sequenceDiagram
    actor User
    participant Browser
    participant Auth as Auth Blueprint
    participant Security
    participant DB as SQLite
    User->>Browser: Enter credentials
    Browser->>Auth: POST login with CSRF token
    Auth->>Security: Reserve rate-limit attempt
    Security->>DB: Check account/IP counters
    Auth->>DB: Lookup active account
    Auth->>Auth: Verify password hash
    Auth->>Security: Create session for verified credential
    Security->>DB: Insert hashed session token
    Auth-->>Browser: Signed session cookie and dashboard redirect
    Browser->>Security: Subsequent request
    Security->>DB: Revalidate active account, session and current credential hash
```

## Attendance write sequence

```mermaid
sequenceDiagram
    actor Teacher
    participant App as Teacher Blueprint
    participant DB as SQLite
    Teacher->>App: GET assigned register/date
    App->>DB: Check active teacher ownership and roster
    App-->>Teacher: Register with CSRF and roster version
    Teacher->>App: POST statuses and version
    App->>DB: BEGIN IMMEDIATE
    App->>DB: Recheck ownership, date, leave, roster, current version
    alt Valid direct edit
      App->>DB: Batch upsert attendance and audit records
      App->>DB: COMMIT
      App-->>Teacher: Success
    else Locked prior record
      App->>DB: Create correction request and change items
      App->>DB: COMMIT
      App-->>Teacher: Await administrator review
    else Stale or unauthorized
      App->>DB: Rollback
      App-->>Teacher: Error
    end
```

## Academic-year rollover

Preview computes the exact destination class, roll, retained/graduated students, assignments and timetable slots; the server stores a fingerprint. Apply requires the same plan, typed target year, administrator password and explicit early rollover approval when applicable. All snapshots, changes and copied assignments commit together, or none do. Historical records retain their original assignment.

## Representative routes

All paths are stable from the prior working release; Blueprint endpoint names are internal.

| Method | Route | Access |
|---|---|---|
| GET/POST | /login | Public, throttled, CSRF-protected POST |
| POST | /logout | Session token + CSRF |
| GET/POST | /account/password | Authenticated account |
| GET | /admin | Administrator |
| GET/POST | /admin/students, /admin/teachers, /admin/assignments | Administrator |
| GET/POST | /admin/timetable, /admin/leave, /admin/corrections | Administrator |
| GET/POST | /admin/promote | Administrator, reauthentication on apply |
| GET | /teacher | Teacher |
| GET/POST | /teacher/attendance/<assignment_id> | Authorized teacher |
| GET/POST | /teacher/students/<aid>/<sid> | Authorized teacher and current roster |
| GET | /reports | Admin or teacher within permitted scope |
| GET | /reports/export/<fmt> | Same scope as reports |

## Design decisions

Use server-rendered HTML instead of a frontend framework to keep dependencies and project size small. SQLite works for a single-host demonstration. Blueprints isolate HTTP responsibilities without introducing a large framework. Queries remain explicit and parameterized. WAL does not make SQLite a multi-writer distributed database; use PostgreSQL and a migration plan if deploying across multiple servers or handling larger simultaneous workloads.
