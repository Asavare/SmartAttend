"""SmartAttend application entry point and factory."""

from flask import Flask, render_template, url_for
import logging
import sqlite3
from werkzeug.exceptions import SecurityError
from database import prepare_database
from security import configure_security
from routes import register_blueprints
from services.attendance import DAYS


def create_app():
    app = Flask(__name__)
    configure_security(app)
    app.logger.setLevel(logging.INFO)
    prepare_database()
    register_blueprints(app)

    @app.context_processor
    def template_helpers():
        def export_url(fmt, f, student_id=None):
            params = {
                k: f[k]
                for k in (
                    "start",
                    "end",
                    "period",
                    "class_id",
                    "subject_id",
                    "year",
                    "threshold",
                    "q",
                )
            }
            if f["shortage"]:
                params["shortage"] = "1"
            if student_id is not None:
                return url_for(
                    "reports.download_student_report",
                    fmt=fmt,
                    student_id=student_id,
                    **params,
                )
            return url_for("reports.download_attendance_report", fmt=fmt, **params)

        return {"weekdays": DAYS, "report_export_url": export_url}

    app.register_error_handler(403, forbidden)
    for status in (400, 404, 409, 413, 429, 500, 503):
        app.register_error_handler(status, friendly_error)

    @app.errorhandler(sqlite3.OperationalError)
    def database_error(error):
        if "locked" in str(error).lower() or "busy" in str(error).lower():
            return render_template(
                "error.html",
                code=503,
                message="The database is busy. Please retry shortly.",
            ), 503
        app.logger.error("Database operation failed", exc_info=error)
        return render_template(
            "error.html",
            code=500,
            message="Something went wrong. Contact your administrator.",
        ), 500

    return app


def forbidden(_error):
    return render_template(
        "error.html",
        code=403,
        message="Access denied or the form has expired. Return to the dashboard and reload the form.",
    ), 403


def friendly_error(error):
    if isinstance(error, SecurityError):
        return "Bad request.", 400
    messages = {
        400: "The request could not be processed. Check the supplied values.",
        404: "This page or record was not found.",
        409: "The record has changed or is locked. Reload and try again.",
        413: "The file, request or report is too large. Choose a smaller file or narrower report filters.",
        429: "Too many sign-in or password attempts. Try again in 15 minutes.",
        500: "Something went wrong. Contact your administrator.",
        503: "The service is busy. Please try again shortly.",
    }
    return render_template(
        "error.html", code=error.code, message=messages[error.code]
    ), error.code


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
