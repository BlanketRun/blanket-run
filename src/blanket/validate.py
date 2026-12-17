"""Checks what people send us, before any rule sees it."""

import math

from blanket import clock
from blanket.errors import ApiError
from blanket.scoring import ITEM_TYPES, URGENCY


def bad(message):
    return ApiError(400, "BAD_INPUT", message)


def text(body, field, label, longest=80):
    value = body.get(field)
    if not isinstance(value, str) or not value.strip():
        raise bad(f"Please give {label}.")
    if len(value.strip()) > longest:
        raise bad(f"Please keep {label} under {longest} letters.")
    return value.strip()


def number(value, lowest, highest, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise bad(f"{label} must be a number.")
    if not lowest <= value <= highest:
        raise bad(f"{label} must be between {lowest} and {highest}.")
    return value


def place(body):
    """Where something is. Six decimals is about 10 centimetres."""
    return {
        "lat": round(float(number(body.get("lat"), -90, 90, "lat")), 6),
        "lng": round(float(number(body.get("lng"), -180, 180, "lng")), 6),
    }


def items(body):
    """{"blanket": 20, "jacket": 5}. Types with 0 are dropped."""
    value = body.get("items")
    if not isinstance(value, dict):
        raise bad("Please say how many of which items.")
    clean = {}
    for kind, count in value.items():
        if kind not in ITEM_TYPES:
            raise bad(f"We do not know the item '{kind}'. Use one of: {', '.join(ITEM_TYPES)}.")
        if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 10_000:
            raise bad(f"The number of {kind} must be a whole number from 0 to 10000.")
        if count:
            clean[kind] = count
    if not clean:
        raise bad("Please ask for at least one item.")
    return clean


def urgency(body):
    value = body.get("urgency")
    if value not in URGENCY:
        raise bad(f"Urgency must be one of: {', '.join(URGENCY)}.")
    return value


def need_by(body):
    """Kept as UTC text, so the index sorts it by time."""
    try:
        return clock.iso(clock.parse(body["needBy"]))
    except (TypeError, ValueError, OverflowError, OSError):
        raise bad("needBy must be a time like 2026-12-18T21:00:00+05:30.") from None


def code(body):
    value = body.get("otp")
    if not isinstance(value, str) or len(value) != 4 or not (value.isascii() and value.isdigit()):
        raise bad("The code has 4 digits.")
    return value
