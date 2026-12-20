"""HTTP routes for reports."""

from contextlib import closing
from flask import Blueprint, abort, render_template, url_for
from database import get_connection
from security import login_required
from collections import defaultdict
from flask import send_file
from services.reporting import (
    filters,
    report_data,
    summarize,
    grouped,
    COLORS,
    STATUSES,
)
from services.exports import build_export, excel_file, pdf_file

bp = Blueprint("reports", __name__)


def download(fmt, student_id=None):
    if fmt not in ("xlsx", "pdf"):
        abort(404)
    f = filters()
    data = build_export(f, student_id, max_records=30_000 if fmt == "pdf" else 100_000)
    file = excel_file(data) if fmt == "xlsx" else pdf_file(data)
    file_name = f"SmartAttend_{'student_' + str(student_id) if student_id is not None else 'attendance'}_{f['start']}_to_{f['end']}.{fmt}"
    mime = (
        "application/pdf"
        if fmt == "pdf"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response = send_file(
        file, as_attachment=True, download_name=file_name, mimetype=mime, max_age=0
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.route("/reports", methods=["GET"])
@login_required(None)
def index():
    f = filters()
    with closing(get_connection()) as db, db:
        db.execute("BEGIN")
        students, records, classes, subjects, years = report_data(db, f)
    buckets = defaultdict(list)
    for r in records:
        buckets[r["student_id"]].append(r)
    table = []
    for sid, student in students.items():
        metrics = summarize(buckets[sid])
        rate = metrics["rate"]
        table.append(
            dict(
                student=student,
                metrics=metrics,
                low=rate is not None and rate < f["threshold"],
            )
        )
    table.sort(
        key=lambda x: (
            x["metrics"]["rate"] is None,
            x["metrics"]["rate"] if x["metrics"]["rate"] is not None else 0,
            x["student"]["full_name"],
            x["student"]["student_id"],
        )
    )
    shortage_count = sum(r["low"] for r in table)
    no_rate = sum(r["metrics"]["rate"] is None for r in table)
    visible = [r for r in table if r["low"]] if f["shortage"] else table
    summary = summarize(records)
    trend = grouped(records, lambda r: r["attendance_date"])
    class_stats = grouped(
        records, lambda r: f"{r['recorded_grade']:02d}-{r['recorded_section']}"
    )
    subject_stats = grouped(records, lambda r: r["subject_name"])
    # Keep the search and filter scope stable for drill-down.
    detail_params = {
        k: f[k]
        for k in (
            "class_id",
            "subject_id",
            "year",
            "start",
            "end",
            "period",
            "threshold",
            "q",
        )
    }
    for r in visible:
        r["url"] = url_for(
            "reports.student_history",
            student_id=r["student"]["student_id"],
            **detail_params,
        )
    return render_template(
        "attendance_reports.html",
        f=f,
        classes=classes,
        subjects=subjects,
        years=years,
        summary=summary,
        trend=trend,
        class_stats=class_stats,
        subject_stats=subject_stats,
        table=visible,
        student_count=len(students),
        shortage_count=shortage_count,
        no_rate=no_rate,
        colors=COLORS,
        statuses=STATUSES,
    )


@bp.route("/reports/student/<int:student_id>", methods=["GET"])
@login_required(None)
def student_history(student_id):
    f = filters()
    with closing(get_connection()) as db, db:
        db.execute("BEGIN")
        students, records, _, _, _ = report_data(db, f, student_id=student_id)
    student = students[student_id]
    summary = summarize(records)
    back = url_for(
        "reports.index",
        **{
            k: f[k]
            for k in (
                "class_id",
                "subject_id",
                "year",
                "start",
                "end",
                "period",
                "threshold",
                "q",
            )
        },
    )
    return render_template(
        "student_history.html",
        f=f,
        student=student,
        records=records,
        summary=summary,
        subject_stats=grouped(records, lambda r: r["subject_name"]),
        back=back,
        statuses=STATUSES,
        colors=COLORS,
    )


@bp.route("/reports/export/<fmt>", methods=["GET"])
@login_required(None)
def download_attendance_report(fmt):
    return download(fmt)


@bp.route("/reports/student/<int:student_id>/export/<fmt>", methods=["GET"])
@login_required(None)
def download_student_report(student_id, fmt):
    return download(fmt, student_id)
