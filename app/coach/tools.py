"""The coach's write tools, in pure code: plain week dicts in, a new week out.

The model only names a tool and its arguments. Everything that decides whether
a change is allowed, and what the week looks like after it, lives here — so a
bad call is rejected with a reason the model can correct, and nothing reaches
the database until the user accepts the preview.

Week dict: today_index (first day that may change; 7 for a past week) and
sessions, each with id, day_index, position, kind, focus, status,
planned_effort, locked (logged sets, a matched import or a check-in) and items
(id, position, exercise slug, sets, reps, duration_seconds, distance_meters).
"""

import copy
import re

from app.coach import board, rebalancer, volume

# Mirror app.models; kept here so this module stays free of SQLAlchemy.
PLANNED_EFFORTS = ("easy", "hard")
SESSION_KINDS = ("run", "ride", "gym", "mobility", "rest")

MAX_FOCUS_LENGTH = 40
MAX_ITEMS_PER_SESSION = 12

_DAY = {"type": "integer", "description": "0 = Monday … 6 = Sunday"}
_NULLABLE_INT = {"type": ["integer", "null"]}
_NULLABLE_EFFORT = {"anyOf": [{"type": "string", "enum": list(PLANNED_EFFORTS)}, {"type": "null"}]}


# Every call carries its own one-line reason for the user, so the explanation
# arrives with the change instead of needing a second round trip.
_REASON = {"type": "string", "description": "One short sentence for the user, without numbers you calculated."}


def _tool(name, description, properties):
    properties = {**properties, "reason": _REASON}
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool(
        "move_session",
        "Move a planned session to another day of this week, today or later. It goes last on that day.",
        {"session_id": {"type": "integer"}, "day": _DAY},
    ),
    _tool(
        "remove_session",
        "Take a planned session off the week (for rest). Nothing is made up elsewhere.",
        {"session_id": {"type": "integer"}},
    ),
    _tool(
        "swap_exercise",
        "Replace one exercise in a planned session with another catalog exercise of the same category; "
        "runs swap only to runs and rides to rides. Its volume stays.",
        {"item_id": {"type": "integer"}, "exercise": {"type": "string", "description": "catalog slug"}},
    ),
    _tool(
        "adjust_item",
        "Change one exercise's planned volume. Give only the fields its current volume uses "
        "(sets+reps, sets+duration_seconds, distance_meters, or duration_seconds); the rest null. "
        "Use only numbers the user gave or that appear in the week.",
        {
            "item_id": {"type": "integer"},
            "sets": _NULLABLE_INT,
            "reps": _NULLABLE_INT,
            "duration_seconds": _NULLABLE_INT,
            "distance_meters": {"type": ["number", "null"]},
        },
    ),
    _tool(
        "set_planned_effort",
        "Plan a session as easy or hard, or clear it with null. Only used until the session is done.",
        # anyOf, not a type list: the strict-schema check rejects an enum beside ["string", "null"].
        {"session_id": {"type": "integer"}, "effort": _NULLABLE_EFFORT},
    ),
    _tool(
        "add_session",
        "Add a planned session on a day from today on. Each exercise takes one volume shape, the rest null: "
        "sets+reps, sets+duration_seconds, distance_meters, or duration_seconds. "
        "Volumes must be numbers from the user's weeks (read them with get_week) or from their request; "
        "distances are metres and times seconds, so the user's 12 km is 12000 and 45 min is 2700. "
        "A rest session has no exercises.",
        {
            "week_start": {"type": "string", "description": "The Monday of the week, YYYY-MM-DD"},
            "day": _DAY,
            "kind": {"type": "string", "enum": list(SESSION_KINDS)},
            "focus": {"type": "string", "description": "Short name shown on the board, e.g. Easy run or Legs & Glutes"},
            "planned_effort": _NULLABLE_EFFORT,
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "exercise": {"type": "string", "description": "catalog slug"},
                        "sets": _NULLABLE_INT,
                        "reps": _NULLABLE_INT,
                        "duration_seconds": _NULLABLE_INT,
                        "distance_meters": {"type": ["number", "null"]},
                    },
                    "required": ["exercise", "sets", "reps", "duration_seconds", "distance_meters"],
                    "additionalProperties": False,
                },
            },
        },
    ),
]


class ToolError(ValueError):
    pass


def _day_name(day_index):
    return board.DOW_LABELS[day_index].title()


def _session(week, session_id):
    for session in week["sessions"]:
        if session["id"] == session_id:
            return session
    raise ToolError(f"No session {session_id} this week.")


def _item(week, item_id):
    for session in week["sessions"]:
        for item in session["items"]:
            if item["id"] == item_id:
                return session, item
    raise ToolError(f"No exercise {item_id} this week.")


# History stays as it was: past days, finished sessions and anything with
# logged work are the user's record, not the coach's to rearrange.
def _editable(week, session):
    label = f"{_day_name(session['day_index'])}'s {session['focus']}"
    if session["status"] != "planned":
        raise ToolError(f"{label} is {session['status']}; only planned sessions can change.")
    if session["day_index"] < week["today_index"]:
        raise ToolError(f"{label} is already past.")
    if session["locked"]:
        raise ToolError(f"{label} has logged work; it can't change.")


def _move(week, args, _catalog):
    session = _session(week, args["session_id"])
    day = args["day"]
    if not isinstance(day, int) or not 0 <= day <= 6:
        raise ToolError("day must be 0–6 (Monday–Sunday).")
    _editable(week, session)
    if day < week["today_index"]:
        raise ToolError(f"{_day_name(day)} is already past.")
    if day == session["day_index"]:
        raise ToolError(f"{session['focus']} is already on {_day_name(day)}.")
    last = max((s["position"] for s in week["sessions"] if s["day_index"] == day), default=-1)
    session["day_index"] = day
    session["position"] = last + 1


def _remove(week, args, _catalog):
    session = _session(week, args["session_id"])
    _editable(week, session)
    week["sessions"].remove(session)


def _swap(week, args, catalog):
    session, item = _item(week, args["item_id"])
    _editable(week, session)
    new = catalog.get(args["exercise"])
    if new is None:
        raise ToolError(f"{args['exercise']} is not in the catalog.")
    if item["exercise"] == args["exercise"]:
        raise ToolError(f"Exercise {item['id']} is already {new['name']}.")
    old = catalog.get(item["exercise"]) or {"category": None, "activity_type": None}
    if new["category"] != old["category"]:
        raise ToolError(f"Exercise {item['id']} needs a {old['category']} exercise; {new['name']} is {new['category']}.")
    # The import matcher pairs a session with a workout by type.
    if old["activity_type"] != new["activity_type"]:
        raise ToolError(f"Exercise {item['id']} is a {old['activity_type']}; {new['name']} is a {new['activity_type']}.")
    item["exercise"] = args["exercise"]


_SHAPE_FIELDS = {
    "sets_reps": ("sets", "reps"),
    "sets_seconds": ("sets", "duration_seconds"),
    "distance": ("distance_meters",),
    "duration": ("duration_seconds",),
}
_FIELD_WORDS = {"sets": "sets", "reps": "reps", "duration_seconds": "duration", "distance_meters": "distance"}
VOLUME_FIELDS = ("sets", "reps", "duration_seconds", "distance_meters")


def _limits(shape):
    """(low, high, what, unit) per field — the same limits as editing by hand."""
    if shape == "sets_seconds":
        seconds = (*volume.LIMITS["seconds"], "seconds", "")
    else:
        seconds = (1, volume.MAX_MINUTES * 60, "duration", " seconds")
    return {
        "sets": (*volume.LIMITS["sets"], "sets", ""),
        "reps": (*volume.LIMITS["reps"], "reps", ""),
        "duration_seconds": seconds,
        "distance_meters": (1, volume.MAX_DISTANCE_METERS, "distance", " meters"),
    }


def _adjust(week, args, catalog):
    session, item = _item(week, args["item_id"])
    _editable(week, session)
    shape = volume.item_shape({**item, "activity_type": catalog.get(item["exercise"], {}).get("activity_type")})
    fields = _SHAPE_FIELDS.get(shape)
    if fields is None:
        raise ToolError(f"Exercise {item['id']} has no volume to adjust.")
    words = " and ".join(_FIELD_WORDS[f] for f in fields)
    if any(args[f] is None for f in fields):
        raise ToolError(f"Exercise {item['id']} needs {words}.")
    if any(args[f] is not None for f in VOLUME_FIELDS if f not in fields):
        raise ToolError(f"Exercise {item['id']} only takes {words}.")
    limits = _limits(shape)
    for field in fields:
        low, high, what, unit = limits[field]
        if not low <= args[field] <= high:
            raise ToolError(f"{what} must be {low:g}–{high:g}{unit}.")
    if all(args[f] == item[f] for f in fields):
        raise ToolError(f"Exercise {item['id']} already has that volume.")
    for field in fields:
        item[field] = args[field]


# Which catalog exercises a session of each kind may hold; the import matcher
# pairs run and ride sessions with workouts by type.
_FITS_KIND = {
    "run": lambda e: e["category"] == "endurance" and e["activity_type"] == "Run",
    "ride": lambda e: e["category"] == "endurance" and e["activity_type"] == "Cycle",
    "gym": lambda e: e["category"] == "strength",
    "mobility": lambda e: e["category"] in ("mobility", "stretching", "meditation"),
}


def _new_id(ids, floor=0):
    # Negative until accepted: the database gives the real id then. A multi-week
    # draft passes a floor so new ids stay unique across its weeks.
    return min([0, floor, *ids]) - 1


def _new_item(raw, kind, catalog, item_id, position, empty_runs=False):
    entry = catalog.get(raw["exercise"])
    if entry is None:
        raise ToolError(f"{raw['exercise']} is not in the catalog.")
    if not _FITS_KIND[kind](entry):
        raise ToolError(f"{entry['name']} doesn't fit a {kind} session.")
    item = {"id": item_id, "position": position, "exercise": raw["exercise"], **{f: raw[f] for f in VOLUME_FIELDS}}
    shape = volume.item_shape(item)
    # An imported interval run has no volume the app can hold; the user fills in its distance (#30).
    if shape == "none" and empty_runs and entry["activity_type"] == "Run":
        return item
    fields = _SHAPE_FIELDS.get(shape)
    if fields is None:
        raise ToolError(f"{entry['name']} needs a volume.")
    if any(item[f] is not None for f in VOLUME_FIELDS if f not in fields):
        raise ToolError(f"{entry['name']} takes only one volume: " + " and ".join(_FIELD_WORDS[f] for f in fields) + ".")
    limits = _limits(shape)
    for field in fields:
        low, high, what, unit = limits[field]
        if not low <= item[field] <= high:
            raise ToolError(f"{what} must be {low:g}–{high:g}{unit}.")
    return item


def _add(week, args, catalog):
    day = args["day"]
    if not isinstance(day, int) or not 0 <= day <= 6:
        raise ToolError("day must be 0–6 (Monday–Sunday).")
    if day < week["today_index"]:
        raise ToolError(f"{_day_name(day)} is already past.")
    kind = args["kind"]
    if kind not in SESSION_KINDS:
        raise ToolError(f"kind must be one of {', '.join(SESSION_KINDS)}.")
    focus = (args["focus"] or "").strip()
    if not 1 <= len(focus) <= MAX_FOCUS_LENGTH:
        raise ToolError(f"focus must be 1–{MAX_FOCUS_LENGTH} characters.")
    if args["planned_effort"] is not None and args["planned_effort"] not in PLANNED_EFFORTS:
        raise ToolError("planned_effort must be easy, hard or null.")
    raw_items = args["items"]
    if kind == "rest":
        if raw_items:
            raise ToolError("A rest session has no exercises.")
    elif not 1 <= len(raw_items) <= MAX_ITEMS_PER_SESSION:
        raise ToolError(f"A {kind} session needs at least one exercise and at most {MAX_ITEMS_PER_SESSION}.")
    item_ids = [i["id"] for s in week["sessions"] for i in s["items"]]
    items = []
    for position, raw in enumerate(raw_items):
        items.append(_new_item(raw, kind, catalog, _new_id(item_ids + [i["id"] for i in items], week.get("new_item_id_floor", 0)), position, week.get("empty_runs", False)))
    week["sessions"].append(
        {
            "id": _new_id([s["id"] for s in week["sessions"]], week.get("new_id_floor", 0)),
            "day_index": day,
            "position": max((s["position"] for s in week["sessions"] if s["day_index"] == day), default=-1) + 1,
            "kind": kind,
            "focus": focus,
            "status": "planned",
            "planned_effort": args["planned_effort"],
            "locked": False,
            "items": items,
        }
    )


def _effort(week, args, _catalog):
    session = _session(week, args["session_id"])
    if args["effort"] is not None and args["effort"] not in PLANNED_EFFORTS:
        raise ToolError("effort must be easy, hard or null.")
    _editable(week, session)
    session["planned_effort"] = args["effort"]


_APPLY = {
    "move_session": _move,
    "remove_session": _remove,
    "swap_exercise": _swap,
    "adjust_item": _adjust,
    "set_planned_effort": _effort,
    "add_session": _add,
}


def apply(week, call, catalog):
    handler = _APPLY.get(call["name"])
    if handler is None:
        raise ToolError(f"Unknown tool {call['name']}.")
    after = copy.deepcopy(week)
    try:
        handler(after, call["input"], catalog)
    except (KeyError, TypeError) as err:
        raise ToolError(f"Bad arguments for {call['name']}: {err}.") from None
    return after


def apply_all(week, calls, catalog):
    """Applies each call in turn; a rejected call leaves the week as it was."""
    errors = []
    for call in calls:
        try:
            week = apply(week, call, catalog)
            errors.append(None)
        except ToolError as err:
            errors.append(str(err))
    return week, errors


def touched(before, after):
    """{id: session} before and after for every session that differs (None = absent)."""
    old = {s["id"]: s for s in before["sessions"]}
    new = {s["id"]: s for s in after["sessions"]}
    ids = [i for i in list(old) + [i for i in new if i not in old] if old.get(i) != new.get(i)]
    return {i: old.get(i) for i in ids}, {i: new.get(i) for i in ids}


def _exercise_name(catalog, slug):
    return catalog[slug]["name"] if slug in catalog else "Exercise"


def change_lines(before, after, catalog, units):
    old_sessions, new_sessions = touched(before, after)
    lines = []
    for session_id, old in old_sessions.items():
        new = new_sessions[session_id]
        if old is None:
            summary = board.session_summary(new["kind"], new["items"], units)
            lines.append(f"{new['focus']} on {_day_name(new['day_index'])}: added" + (f" ({summary})" if summary else ""))
            continue
        if new is None:
            lines.append(f"{old['focus']} on {_day_name(old['day_index'])}: removed")
            continue
        if new["day_index"] != old["day_index"]:
            lines.append(f"{old['focus']}: {_day_name(old['day_index'])} → {_day_name(new['day_index'])}")
        for was, now in zip(old["items"], new["items"]):
            if now["exercise"] != was["exercise"]:
                lines.append(f"{old['focus']} · {_exercise_name(catalog, was['exercise'])} → {_exercise_name(catalog, now['exercise'])}")
            if any(now[f] != was[f] for f in VOLUME_FIELDS):
                name = _exercise_name(catalog, now["exercise"])
                lines.append(f"{old['focus']} · {name}: {board.item_volume(was, units)} → {board.item_volume(now, units)}")
        if new["planned_effort"] != old["planned_effort"]:
            lines.append(f"{old['focus']}: " + (f"planned {new['planned_effort']}" if new["planned_effort"] else "no planned effort"))
    return lines


def _conflict_key(conflict):
    return (conflict["rule"], conflict["reason"], frozenset(conflict["session_ids"]))


def rebuild(rebalancer_sessions, after, catalog):
    """The rebalancer's view of a draft: moved days, new efforts and muscle groups."""
    planned = {s["id"]: s for s in after["sessions"]}
    in_week = {s["id"] for s in rebalancer_sessions if s["day_index"] >= 0}
    rebuilt = []
    for session in rebalancer_sessions:
        if session["id"] not in in_week:
            rebuilt.append(session)  # last week's tail, untouched
            continue
        new = planned.get(session["id"])
        if new is None:
            continue
        groups = {catalog[i["exercise"]]["muscle_group"] for i in new["items"] if i["exercise"] in catalog} - {None, "none"}
        rebuilt.append(
            {
                **session,
                "day_index": new["day_index"],
                "position": new["position"],
                "planned_effort": new["planned_effort"],
                "muscle_groups": groups or session["muscle_groups"],
            }
        )
    # Sessions the draft adds: nothing done yet, so only the plan counts.
    for new in after["sessions"]:
        if new["id"] < 0:
            groups = {catalog[i["exercise"]]["muscle_group"] for i in new["items"] if i["exercise"] in catalog} - {None, "none"}
            rebuilt.append(
                {
                    **{f: new[f] for f in ("id", "day_index", "position", "kind", "status", "focus", "planned_effort")},
                    "srpe": None,
                    "z3_minutes": None,
                    "muscle_groups": groups,
                    "hard_set_groups": set(),
                    "rated_set_groups": set(),
                }
            )
    return rebuilt


def is_new_conflict(rebalancer_sessions):
    existing = {_conflict_key(c) for c in rebalancer.check_week(rebalancer_sessions)}
    return lambda conflict: _conflict_key(conflict) not in existing


# AC-05: a proposal may not add a spacing clash. Clashes already in the week are
# the user's to see on the Week check, not a reason to block every change.
def new_conflicts(rebalancer_sessions, after, catalog, tail=None):
    """tail, when given, replaces last week's final days: that week's draft, so
    a clash across Sunday → Monday between two drafted weeks is found (#29).
    What counts as new is still judged against the board."""
    is_new = is_new_conflict(rebalancer_sessions)
    return [c for c in rebalancer.check_week(rebuild(with_tail(rebalancer_sessions, tail), after, catalog)) if is_new(c)]


def with_tail(rebalancer_sessions, tail):
    if tail is None:
        return rebalancer_sessions
    return [s for s in rebalancer_sessions if s["day_index"] >= 0] + tail


def tail_of(rebalancer_sessions, draft, catalog):
    """A drafted week's final days, as the following week sees them: days shifted negative."""
    first = rebalancer.DAYS_PER_WEEK - rebalancer.LOOKBACK_DAYS
    return [
        {**s, "day_index": s["day_index"] - rebalancer.DAYS_PER_WEEK}
        for s in rebuild(rebalancer_sessions, draft, catalog)
        if s["day_index"] >= first
    ]


_NUMBER = re.compile(r"\d+(?:\.\d+)?")

# The user says "12 km" or "45 min"; sessions store metres and seconds. Code
# converts, so the coach can use the user's number without computing it.
METERS_PER_MILE = 1609.344
_UNITS = [
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:km|k|kilomet(?:er|re)s?|quil[oô]metros?)\b", re.IGNORECASE), 1000),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:mi|miles?)\b", re.IGNORECASE), METERS_PER_MILE),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:h|hrs?|hours?|horas?)\b", re.IGNORECASE), 3600),
    # 20' is how many plans write 20 minutes.
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:(?:min|mins|minutes?|minutos?)\b|['′’](?!['′’]))", re.IGNORECASE), 60),
]
_HOURS_MINUTES = re.compile(r"\b(\d+)\s*h\s*(\d{1,2})(?!\d)", re.IGNORECASE)
_MINUTES_SECONDS = re.compile(r"\b(\d+):(\d{2})\b")
_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d{1,2}(?!\d))")


def unit_conversions(text):
    """Every number the text gives with a unit, in the unit sessions store it in."""
    text = _DECIMAL_COMMA.sub(".", text)
    single = [float(n) * factor for pattern, factor in _UNITS for n in pattern.findall(text)]
    paired = [int(a) * big + int(b) * small for pattern, big, small in ((_HOURS_MINUTES, 3600, 60), (_MINUTES_SECONDS, 60, 1)) for a, b in pattern.findall(text)]
    return " ".join(str(round(n, 2)) for n in single + paired)


def _numbers(text):
    return {round(float(n), 2) for n in _NUMBER.findall(text)}


# "The LLM never computes": any number in the coach's words must already be in
# what it was given or in the code-written change lines.
def stray_numbers(text, allowed_text):
    allowed = _numbers(allowed_text)
    return [n for n in _NUMBER.findall(text) if round(float(n), 2) not in allowed]
