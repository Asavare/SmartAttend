"""Read-only PDF and Excel exports from the authorized report dataset."""

from collections import defaultdict
from contextlib import closing
from io import BytesIO
from datetime import date
from html import escape

from flask import session
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    LongTable,
    TableStyle,
)

from database import get_connection
from services.reporting import report_data, summarize, grouped, STATUSES

NAVY = "17344A"
TEAL = "116F64"
PALE = "EFF5F4"
POLICY = "Attendance rate = (Present + Late) / (Present + Late + Absent). Excused and unrecorded periods excluded. Shortage uses the unrounded rate."
METRIC_HEADERS = [
    "Present",
    "Absent",
    "Late",
    "Excused",
    "Eligible",
    "Recorded",
    "Attendance rate",
]


def assessment(metrics, threshold):
    r = metrics["rate"]
    return (
        "No eligible data"
        if r is None
        else ("Shortage" if r < threshold else "On track")
    )


def measure(metrics):
    return [metrics["counts"][s] for s in STATUSES] + [
        metrics["eligible"],
        metrics["total"],
        None if metrics["rate"] is None else metrics["rate"] / 100,
    ]


def build_export(f, student_id=None, max_records=100_000):
    # EXACTLY the same database authorization, search and dates as the reports page.
    with closing(get_connection()) as db, db:
        db.execute("BEGIN")
        students, records, classes, subjects, _ = report_data(
            db, f, student_id=student_id, max_records=max_records
        )
    by_id = defaultdict(list)
    for r in records:
        by_id[r["student_id"]].append(r)
    rows = [(s, summarize(by_id[sid])) for sid, s in students.items()]
    rows.sort(
        key=lambda x: (
            x[1]["rate"] is None,
            x[1]["rate"] if x[1]["rate"] is not None else 0,
            x[0]["full_name"],
            x[0]["student_id"],
        )
    )
    shortage = sum(assessment(m, f["threshold"]) == "Shortage" for _, m in rows)
    no_data = sum(m["rate"] is None for _, m in rows)
    visible = [
        (s, m)
        for s, m in rows
        if student_id is not None
        or not f["shortage"]
        or assessment(m, f["threshold"]) == "Shortage"
    ]
    visible_ids = {s["student_id"] for s, _ in visible}
    detail_records = [r for r in records if r["student_id"] in visible_ids]
    class_label = next(
        (
            f"{c['grade']}-{c['section']}"
            for c in classes
            if c["class_id"] == f["class_id"]
        ),
        "All classes",
    )
    subject_label = next(
        (s["subject_name"] for s in subjects if s["subject_id"] == f["subject_id"]),
        "All subjects",
    )
    title = (
        "Student attendance report" if student_id is not None else "Attendance report"
    )
    meta = [
        ("Period", f"{f['start']} to {f['end']}"),
        (
            "Access scope",
            "School-wide"
            if session.get("role") == "admin"
            else "My active assignments",
        ),
        ("Class filter", class_label),
        ("Subject filter", subject_label),
        ("Academic year", f["year"] or "All years"),
        (
            "Search",
            (f["q"] or "All students")
            if student_id is None
            else "Individual student history",
        ),
        ("Threshold", f"{f['threshold']}%"),
        (
            "Directory filter",
            "Shortage only"
            if f["shortage"] and student_id is None
            else "All matching students",
        ),
        ("Students in summary", len(students)),
        ("Directory students", len(visible)),
        ("Students below threshold", shortage),
        ("Students with no eligible data", no_data),
        (
            "Summary scope",
            "All matching students; shortage-only affects directory and record details, not summary figures.",
        ),
        (
            "Current enrollment",
            "Student class and roll in directory are current; record details use the recorded class.",
        ),
        ("Calculation", POLICY),
    ]
    if student_id is not None:
        s = students[student_id]
        meta[0:0] = [
            ("Student", s["full_name"]),
            ("Admission no.", s["admission_no"]),
            ("Current class", f"{s['grade']}-{s['section']}"),
            ("Roll", s["roll_no"]),
        ]
    directory = [
        [
            s["admission_no"],
            s["full_name"],
            f"{s['grade']}-{s['section']}",
            s["roll_no"],
            "Active" if s["is_active"] else "Inactive",
            *measure(m),
            assessment(m, f["threshold"]),
        ]
        for s, m in visible
    ]

    def group_table(label, key):
        return (
            [label, *METRIC_HEADERS],
            [[g["label"], *measure(g)] for g in grouped(records, key)],
        )

    record_headers = [
        "Date",
        "Admission no.",
        "Student",
        "Recorded class",
        "Subject",
        "Academic year",
        "Teacher",
        "Status",
    ]
    record_rows = [
        [
            date.fromisoformat(r["attendance_date"]),
            r["admission_no"],
            r["full_name"],
            f"{r['recorded_grade']}-{r['recorded_section']}",
            r["subject_name"],
            r["academic_year"],
            r["teacher_name"],
            r["status"],
        ]
        for r in detail_records
    ]
    return dict(
        title=title,
        meta=meta,
        summary=summarize(records),
        student_id=student_id,
        directory=(
            [
                "Admission no.",
                "Student",
                "Current class",
                "Roll",
                "Enrollment",
                *METRIC_HEADERS,
                "Assessment",
            ],
            directory,
        ),
        groups=[
            (
                "By class",
                group_table(
                    "Recorded class",
                    lambda r: f"{r['recorded_grade']:02d}-{r['recorded_section']}",
                ),
            ),
            ("By subject", group_table("Subject", lambda r: r["subject_name"])),
            ("Daily trend", group_table("Date", lambda r: r["attendance_date"])),
        ],
        details=(record_headers, record_rows),
    )


def excel_file(data):
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    row_counts = defaultdict(int)

    def add_row(sheet, row):
        sheet.append(row)
        row_counts[sheet.title] += 1
        n = row_counts[sheet.title]
        # Force all text to be literal, including names that start with "=".
        for j in range(1, len(row) + 1):
            cell = sheet.cell(n, j)
            if isinstance(cell.value, str):
                cell.data_type = "s"
            if isinstance(cell.value, date):
                cell.number_format = "yyyy-mm-dd"

    def header(sheet, row):
        for c in sheet[row]:
            c.fill = PatternFill("solid", fgColor=NAVY)
            c.font = Font(color="FFFFFF", bold=True)
            c.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.row_dimensions[row].height = 30

    add_row(ws, ["SmartAttend | " + data["title"], ""])
    header(ws, 1)
    for k, v in data["meta"]:
        add_row(ws, [k, v])
    add_row(ws, ["Metric", "Value"])
    header(ws, ws.max_row)
    for k, v in zip(METRIC_HEADERS, measure(data["summary"])):
        add_row(ws, [k, v])
        if k == "Attendance rate":
            ws.cell(ws.max_row, 2).number_format = "0.0%"
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 95
    for i in range(2, ws.max_row + 1):
        ws.cell(i, 2).alignment = Alignment(wrap_text=True, vertical="center")
        if isinstance(ws.cell(i, 2).value, str) and len(ws.cell(i, 2).value) > 90:
            ws.row_dimensions[i].height = 42
    ws.freeze_panes = "A2"

    def table_sheet(name, pair):
        sheet = wb.create_sheet(name)
        headers, rows = pair
        add_row(sheet, headers)
        header(sheet, 1)
        widths = [max(12, len(h) + 3) for h in headers]
        rate_col = (
            headers.index("Attendance rate") + 1
            if "Attendance rate" in headers
            else None
        )
        assess_col = (
            headers.index("Assessment") + 1 if "Assessment" in headers else None
        )
        status_col = headers.index("Status") + 1 if "Status" in headers else None
        for row in rows:
            add_row(sheet, row)
            n = row_counts[sheet.title]
            for j, value in enumerate(row):
                if value is not None:
                    widths[j] = max(widths[j], min(42, len(str(value)) + 2))
            if rate_col:
                sheet.cell(n, rate_col).number_format = "0.0%"
            if assess_col and row[assess_col - 1] == "Shortage":
                sheet.cell(n, assess_col).fill = PatternFill("solid", fgColor="FDE8E7")
                sheet.cell(n, assess_col).font = Font(color="A52A32", bold=True)
            if status_col:
                status = row[status_col - 1]
                tint = {
                    "Present": "E0F2E9",
                    "Absent": "FDE8E7",
                    "Late": "FFF1CE",
                    "Excused": "E8EDF4",
                }
                if status in tint:
                    sheet.cell(n, status_col).fill = PatternFill(
                        "solid", fgColor=tint[status]
                    )
        for i, w in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(i)].width = min(w, 44)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_view.showGridLines = False

    table_sheet("Students", data["directory"])
    for name, pair in data["groups"]:
        table_sheet(name, pair)
    table_sheet("Attendance records", data["details"])
    wb.properties.title = "SmartAttend | " + data["title"]
    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out


def pdf_file(data):
    out = BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=landscape(A4),
        leftMargin=30,
        rightMargin=30,
        topMargin=35,
        bottomMargin=37,
        title="SmartAttend | " + data["title"],
        author="SmartAttend",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ExportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=22,
        leading=27,
        textColor=colors.HexColor("#" + NAVY),
        alignment=0,
        spaceAfter=14,
    )
    h = ParagraphStyle(
        "ExportHeading",
        parent=styles["Heading2"],
        fontSize=13,
        textColor=colors.HexColor("#" + TEAL),
        spaceBefore=12,
        spaceAfter=7,
        keepWithNext=True,
    )
    body = ParagraphStyle(
        "ExportCell",
        parent=styles["BodyText"],
        fontSize=8.5,
        leading=11,
        spaceAfter=0,
        textColor=colors.HexColor("#17344A"),
        splitLongWords=True,
    )
    head = ParagraphStyle(
        "ExportHeader", parent=body, fontName="Helvetica-Bold", textColor=colors.white
    )
    story = [Paragraph("SmartAttend", h), Paragraph(escape(data["title"]), title_style)]

    def format_value(value, rate=False):
        if value is None:
            return "No data"
        if rate:
            return f"{value * 100:.1f}%"
        return str(value)

    def add_table(headers, rows, widths=None):
        rate_index = (
            headers.index("Attendance rate") if "Attendance rate" in headers else -1
        )
        cells = [[Paragraph(escape(str(x)), head) for x in headers]]
        for row in rows:
            cells.append(
                [
                    Paragraph(escape(format_value(x, j == rate_index)), body)
                    for j, x in enumerate(row)
                ]
            )
        if len(cells) == 1:
            story.append(Paragraph("No matching records.", body))
            return
        tbl = LongTable(
            cells,
            repeatRows=1,
            colWidths=[doc.width * w for w in widths]
            if widths
            else [doc.width / len(headers)] * len(headers),
            hAlign="LEFT",
        )
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + NAVY)),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#" + PALE)],
                    ),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.HexColor("#" + TEAL)),
                ]
            )
        )
        story.extend([tbl, Spacer(1, 8)])

    story.append(Paragraph("Summary", h))
    add_table(METRIC_HEADERS, [measure(data["summary"])])
    story.append(Paragraph("Report parameters", h))
    add_table(["Parameter", "Value"], data["meta"], [0.25, 0.75])
    for name, (headers, rows) in data["groups"]:
        story.append(Paragraph(escape(name), h))
        add_table(headers, rows, [0.25] + [0.75 / 7] * 7)
    story.append(Paragraph("Student attendance directory", h))
    # A compact PDF directory; full numeric detail is available in Excel.
    headers, rows = data["directory"]
    compact_ids = [0, 1, 2, 3, 5, 6, 7, 8, 11, 12]
    add_table(
        [headers[i] for i in compact_ids],
        [[r[i] for i in compact_ids] for r in rows],
        [0.105, 0.20, 0.075, 0.06, 0.065, 0.065, 0.065, 0.07, 0.115, 0.18],
    )
    if data["student_id"] is not None:
        story.append(Paragraph("Individual attendance history", h))
        add_table(
            *data["details"], [0.105, 0.115, 0.16, 0.09, 0.13, 0.095, 0.18, 0.125]
        )
    else:
        story.append(
            Paragraph(
                "For record-by-record history across multiple students, use the Excel export.",
                body,
            )
        )

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#D6E3E4"))
        canvas.line(doc.leftMargin, 28, doc.pagesize[0] - doc.rightMargin, 28)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#466172"))
        canvas.drawString(doc.leftMargin, 16, "SmartAttend  |  Attendance report")
        canvas.drawRightString(
            doc.pagesize[0] - doc.rightMargin, 16, f"Page {doc.page}"
        )
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    out.seek(0)
    return out
