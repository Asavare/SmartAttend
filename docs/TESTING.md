# Regression and optimisation evidence

Run `python test_smartattend.py` from the project root. It copies only code, static assets and templates into a temporary folder, generates a synthetic database, executes the checks, and deletes that temporary project. It does not open or modify the original database.

## Verified results

- 187 checks passed on Python 3.12 with the locked package versions.
- Directory: 25 rendered edit forms rather than 1,000, with server-side search and pagination. The tested first response was approximately 44 KB.
- Daily schedule: three SQLite SQL statements for three scheduled slots, regardless of number of slots (current year, holiday, combined slot/aggregate query).
- Two distinct teachers submitted registers simultaneously; both authorized writes committed.
- Repeated submission of an outdated register returned HTTP 409.
- Teacher cross-class routes/export, admin-only pages, inactive account sessions, missing CSRF and cross-site mutation requests rejected.
- Admin created and assigned a teacher; assignment was soft-archived. Year rollover rejected without password confirmation, then completed with valid credentials in the temporary database. The original attendance history count remained unchanged.
- Excel and PDF generated successfully, backup integrity checked, and database foreign keys valid.
- HTTPS configuration rejected plain HTTP and known sample passwords; a rotated credential received a Secure host-only cookie and HSTS.
- Upgrade installer verified on a copy of the previous installation: database hash unchanged at install time, all school table row counts preserved after startup, integrity and foreign keys valid.
- Ruff lint/format and JavaScript syntax checks completed.
- Dependency audit: 13 installed, locked runtime packages checked; no known vulnerabilities returned by the advisory database at verification time.

## Static security scanner

Bandit scanned application modules. Four medium-severity B608 SQL-construction warnings remained in academic/report queries, with medium or low confidence. Reviewed: identifier strings and predicates are fixed in code, and dynamic IN lists are placeholder characters generated from server-selected record counts; input values are bound separately. No high-severity findings. This is a manual review of the reported patterns, not an exhaustive security audit.

## Local visual checks

The previous release's UI was checked by the project owner. This release retains the design, with server-side search/pagination in the student directory and an administrator-password confirmation on promotion. Browser-only interactions and visual layout of those changes still need a quick check after installation.

## Limits

Concurrent test covers two authorized writers, not a full load test. Timings are not production benchmarks. Security tests are regression checks, not a penetration test. Report caps are 150,000 records for page reports, 100,000 for Excel, 30,000 for PDF; narrow date/class filters if larger. The academic seed year is fixed for reproducibility.
