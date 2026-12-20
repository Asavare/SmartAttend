"""Form field parsing shared across route modules."""

from datetime import date
from flask import request


def int_field(key):
    try:
        value = int(request.form[key])
        if not -(2**63) <= value <= 2**63 - 1:
            raise ValueError
        return value
    except (KeyError, ValueError, TypeError):
        raise ValueError("Invalid " + key.replace("_", " ") + ".")


def parse_day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError("Choose a valid date.")


def text_field(key, limit, required=True):
    value = request.form.get(key, "").strip()
    if (required and not value) or len(value) > limit:
        raise ValueError(
            f"{key.replace('_', ' ').title()} must be {'1–' if required else 'at most '}{limit} characters."
        )
    return value
