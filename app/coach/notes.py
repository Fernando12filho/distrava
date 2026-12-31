"""Situation notes (#63, UC-16): travel, equipment on hand, little time.

Pure code. A note is {"text", "from", "to"} with ISO dates, both included, and
counts only on those days (AC-19). Something lasting is the training profile's
to hold, so a note always has an end that isn't far away.
"""

from datetime import date

from app.coach.tools import ToolError

MAX_TEXT = 120
MAX_DAYS = 90

TOOL = {
    "name": "remember",
    "description": "Note a situation the user told you about, with its first and last day: travel, equipment on hand, little time. "
    "It's saved when they accept your draft, applies only on those days, and they can delete it. "
    "If they didn't say when it starts or ends, ask first. For their goal or training profile, point them to those instead.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "note": {"type": "string", "description": "The situation in a few words, e.g. Travelling, dumbbells only"},
            "from_date": {"type": "string", "description": "First day, YYYY-MM-DD"},
            "to_date": {"type": "string", "description": "Last day, YYYY-MM-DD"},
            "reason": {"type": "string", "description": "One short sentence for the user, without numbers you calculated."},
        },
        "required": ["note", "from_date", "to_date", "reason"],
        "additionalProperties": False,
    },
}


def parse(args, today):
    text = (args.get("note") or "").strip()
    if not text or len(text) > MAX_TEXT:
        raise ToolError(f"A note needs a text of at most {MAX_TEXT} characters.")
    try:
        start, end = date.fromisoformat(args["from_date"]), date.fromisoformat(args["to_date"])
    except (KeyError, TypeError, ValueError):
        raise ToolError("from_date and to_date must be dates, YYYY-MM-DD.") from None
    if end < start:
        raise ToolError("from_date must come before to_date.")
    if end < today:
        raise ToolError("Those days are past.")
    if (end - start).days >= MAX_DAYS:
        raise ToolError(f"A note lasts at most {MAX_DAYS} days; something lasting belongs in the training profile in Settings.")
    return {"text": text, "from": start.isoformat(), "to": end.isoformat()}


def during(notes, start, end):
    """The notes that count on any day from start to end, both included."""
    return [n for n in notes if date.fromisoformat(n["from"]) <= end and date.fromisoformat(n["to"]) >= start]


def dates_label(note):
    start, end = date.fromisoformat(note["from"]), date.fromisoformat(note["to"])
    return f"{start:%b %d}" if start == end else f"{start:%b %d} – {end:%b %d}"


def line(note):
    return f"Note, {dates_label(note)}: {note['text']}"
