"""Goal setup — the app's own questions, no model involved (UC-17, AC-21).

Pure: which question comes next, what an answer means, the goal in one line,
and how far along its block is. Only "want" is required; a skipped question is
kept in `answers` with value None so it isn't asked again.
"""

from datetime import date, timedelta
from math import ceil, isfinite

from app import analytics

MAX_TEXT = 300
MAX_USUAL_RUN_METERS = 100_000.0

WANTS = {
    "race": "Run a race",
    "run_more": "Run further or more often",
    "strength": "Get stronger",
    "both": "Both running and gym",
    "fit": "Stay fit",
}
RACES = {"5k": "5K", "10k": "10K", "half": "Half marathon", "marathon": "Marathon", "other": "Other"}
STRENGTH = {"muscle": "More muscle", "strength": "More strength", "general": "General fitness"}
FOCUS_WEEKS = (8, 12, 16)

_RACE_LINES = {"5k": "Run a 5K", "10k": "Run a 10K", "half": "Run a half marathon", "marathon": "Run a marathon"}
_STRENGTH_LINES = {"muscle": "Build more muscle", "strength": "Get stronger", "general": "Strength for general fitness"}
_WANT_LINES = {**WANTS, "both": "Running and gym together"}

# What each question says on screen. "why" is the one line that explains the ask.
QUESTIONS = {
    "want": {
        "text": "What do you want from your training?",
        "why": "The coach plans every week toward this. You can change it any time.",
        "kind": "choice",
        "options": list(WANTS.items()),
    },
    "race_distance": {"text": "Which distance?", "why": None, "kind": "choice", "options": list(RACES.items())},
    "race_date": {
        "text": "Do you have a date?",
        "why": "With a date, the weeks count down to it. No date yet? Skip this.",
        "kind": "date",
    },
    "strength_focus": {"text": "What matters most?", "why": None, "kind": "choice", "options": list(STRENGTH.items())},
    "focus_weeks": {
        "text": "How long do you want to focus on this?",
        "why": "Your call. The app doesn't prescribe a length.",
        "kind": "choice",
        "options": [(str(n), f"{n} weeks") for n in FOCUS_WEEKS] + [("none", "No end date")],
    },
    "bigger": {
        "text": "Is this part of something bigger?",
        "why": "Like a first race on the way to a marathon. It helps the coach see where this leads.",
        "kind": "text",
    },
    "days": {
        "text": "How many days can you train?",
        "why": "The coach won't plan more days than this.",
        "kind": "days",
    },
    "usual_run": {
        "text": "How far do you usually run?",
        "why": "The coach only plans distances you've told it or actually run, so it needs a starting point.",
        "kind": "distance",
    },
    "experience": {
        "text": "How many years have you been running and lifting?",
        "why": "Some research rules are different for beginners and for experienced people. 0 if under a year.",
        "kind": "experience",
    },
    "avoid": {
        "text": "Anything hurting or to avoid?",
        "why": "The coach keeps away from it when planning. It can't give injury advice.",
        "kind": "text",
    },
}


def _order(answers, known):
    yield "want"
    want = answers.get("want")
    if want == "race":
        yield "race_distance"
        yield "race_date"
    if want == "strength":
        yield "strength_focus"
    # A race date already says how long the block is.
    if not answers.get("race_date"):
        yield "focus_weeks"
    yield "bigger"
    yield "days"
    # Planned distances must come from the user: their runs, or this answer.
    if want != "strength" and not known.get("has_runs"):
        yield "usual_run"
    yield "experience"
    yield "avoid"


def _prefill(question_id, known):
    if question_id == "want":
        return known.get("goal") or None
    if question_id == "days" and known.get("runs_per_week") is not None and known.get("gym_days_per_week") is not None:
        return {"runs": known["runs_per_week"], "gym": known["gym_days_per_week"]}
    return None


def next_question(answers, known):
    if "want" not in answers:
        return {"id": "want", "required": True, "prefill": _prefill("want", known), **QUESTIONS["want"]}
    for question_id in _order(answers, known):
        if question_id not in answers:
            return {"id": question_id, "required": False, "prefill": _prefill(question_id, known), **QUESTIONS[question_id]}
    return None


def _raw(form, field="value"):
    return (form.get(field) or "").strip()


def _choice(form, allowed, label):
    value = _raw(form)
    if value not in allowed:
        raise ValueError(f"{label} must be one of the listed choices")
    return value


def _text(form, label, field="value"):
    value = _raw(form, field)
    if not value:
        raise ValueError(f"{label} needs a few words, or skip it")
    if len(value) > MAX_TEXT:
        raise ValueError(f"{label} must be at most {MAX_TEXT} characters")
    return value


def _whole(form, field, low, high, optional=False):
    raw = _raw(form, field)
    if not raw and optional:
        return None
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{field.replace('_', ' ')} must be a whole number") from None
    if not low <= value <= high:
        raise ValueError(f"{field.replace('_', ' ')} must be between {low} and {high}")
    return value


def own_text(form):
    return _text(form, "your goal", "text")


def parse_answer(question_id, form, units, today):
    if question_id == "want":
        value = _choice(form, {*WANTS, "own"}, "goal")
        if value == "own":
            own_text(form)
        return value
    if question_id == "race_distance":
        return _choice(form, RACES, "distance")
    if question_id == "strength_focus":
        return _choice(form, STRENGTH, "focus")
    if question_id == "focus_weeks":
        value = _choice(form, {*(str(n) for n in FOCUS_WEEKS), "none"}, "length")
        return None if value == "none" else int(value)
    if question_id == "race_date":
        try:
            day = date.fromisoformat(_raw(form))
        except ValueError:
            raise ValueError("the date must be a real date") from None
        if day < today:
            raise ValueError("the date must be today or later")
        return day
    if question_id == "days":
        return {"runs": _whole(form, "runs", 0, 14), "gym": _whole(form, "gym", 0, 7)}
    if question_id == "usual_run":
        try:
            value = float(_raw(form).replace(",", "."))
        except ValueError:
            raise ValueError("distance must be a number") from None
        meters = round(value * (analytics.METERS_PER_MILE if units == "imperial" else 1000.0), 2)
        if not isfinite(value) or value <= 0 or meters > MAX_USUAL_RUN_METERS:
            raise ValueError("distance must be more than zero and a distance you'd run in one go")
        return meters
    if question_id == "experience":
        return {
            "years_running": _whole(form, "years_running", 0, 80, optional=True),
            "years_lifting": _whole(form, "years_lifting", 0, 80, optional=True),
        }
    if question_id in ("bigger", "avoid"):
        return _text(form, QUESTIONS[question_id]["text"])
    raise ValueError("unknown question")


def summary(answers):
    want = answers.get("want")
    if want == "own":
        return answers.get("want_text") or "Your own goal"
    if want == "race":
        return _RACE_LINES.get(answers.get("race_distance"), "Run a race")
    if want == "strength":
        return _STRENGTH_LINES.get(answers.get("strength_focus"), "Get stronger")
    return _WANT_LINES[want]


def block(starts_on, ends_on, today):
    """Where the goal's stretch of weeks stands, or None with no end date."""
    if ends_on is None:
        return None
    weeks = max(1, ceil(((ends_on - starts_on).days + 1) / 7))
    week = min(weeks, max(1, (today - starts_on).days // 7 + 1))
    return {"week": week, "weeks": weeks, "ended": today > ends_on}


def focus_end(starts_on, weeks):
    return starts_on + timedelta(days=7 * weeks - 1)
