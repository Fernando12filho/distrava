import copy
import json
import queue
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import Blueprint, Response, abort, current_app, jsonify, redirect, render_template, request, stream_with_context, url_for
from sqlalchemy import func

from app import analytics, library
from app.coach import agent, assistant, board, goals, hard_sets, notes, plan_file, progression, rebalancer, rules, set_log, volume
from app.coach import profile as coach_profile
from app.coach import tools as coach_tools
from app.coach.keystore import KeystoreUnavailable
from app.coach.providers import ProviderError
from app.coach.usage import call_cost, format_cost
from app.coach.catalog import ADDABLE_CATEGORIES, SESSION_TEMPLATES, USUAL_DISTANCE
from app.coach.matcher import SESSION_ACTIVITY_TYPES, TICKED_STATUSES, match_sessions
from app.coach.week import DAYS_PER_WEEK, week_start_for
from app.models import (
    PLANNED_EFFORTS,
    Activity,
    ActivityStream,
    CoachConversation,
    CoachExercise,
    CoachGoal,
    CoachNote,
    CoachProposal,
    CoachSession,
    CoachSessionItem,
    CoachSetLog,
    CoachWeek,
    TrainingProfile,
    UserSettings,
)
from app.routes import _effort_view, _get_units, _hr_quality, _resolve_hr_profile, _trim2, get_db
from app.training_rules import (
    HARD_SET_MAX_RIR,
    SETS_PER_MUSCLE_IMPROVE_MIN,
    DISTANCE_BASELINE_WEEKS,
    LONG_RUN_WINDOW_DAYS,
    RETURN_WEEK_FACTORS,
    SETS_PER_MUSCLE_MAINTAIN_MIN,
    USUAL_RUN_WEEKS,
    Z3_BOUNDARY_FRACTION_HRR,
)

bp = Blueprint("coach", __name__, url_prefix="/coach")

# "moved" is set by the rebalancer, never picked by hand.
USER_STATUSES = ("planned", "done", "partial", "skipped")

KIND_LABELS = {"run": "Run", "ride": "Ride", "gym": "Gym", "mobility": "Mobility", "rest": "Rest"}


def _is_fetch():
    return request.headers.get("X-Requested-With") == "fetch"


def _board_url(week_start, session_id=None):
    params = {"week": week_start.isoformat()}
    if session_id is not None:
        params["session"] = session_id
    return url_for("coach.board_page", **params)


def _day_index(raw):
    try:
        value = int(raw)
    except (TypeError, ValueError):
        abort(400)
    if not 0 <= value < DAYS_PER_WEEK:
        abort(400)
    return value


def _plan_of(item):
    return {
        "sets": item.sets,
        "reps": item.reps,
        "duration_seconds": item.duration_seconds,
        "distance_meters": item.distance_meters,
    }


def _log_kind(item):
    return "seconds" if item.duration_seconds and not item.reps else "reps"


def _logged_view(item, units):
    return [
        {
            "id": s.id,
            "set_number": s.set_number,
            "reps": "" if s.reps is None else s.reps,
            "seconds": "" if s.duration_seconds is None else s.duration_seconds,
            "weight": set_log.weight_value(s.weight_kg, units),
            "rir": "" if s.rir is None else s.rir,
            "hard": set_log.is_hard(s.rir),
        }
        for s in item.logged_sets
    ]


def _locked_by_log(item):
    """Logged sets protect an exercise, unless it's back to planned holding only untouched plan copies."""
    if not item.logged_sets:
        return False
    untouched = all(
        s.weight_kg is None and s.rir is None and s.reps == item.reps and s.duration_seconds == item.duration_seconds
        for s in item.logged_sets
    )
    return not (item.session.status == "planned" and untouched)


def _session_view(session, units):
    items = [
        {
            "id": item.id,
            "name": item.exercise.name,
            "slug": item.exercise.slug,
            "category": item.exercise.category,
            "activity_type": item.exercise.activity_type,
            "muscle": item.exercise.muscle_group,
            "sets": item.sets,
            "reps": item.reps,
            "duration_seconds": item.duration_seconds,
            "distance_meters": item.distance_meters,
            "log_kind": _log_kind(item),
            "logged": _logged_view(item, units),
            "locked": _locked_by_log(item),
            "in_library": item.exercise.slug in library.DETAILS,
        }
        for item in session.items
    ]
    for item in items:
        item["volume"] = board.item_volume(item, units)
        item["shape"] = volume.item_shape(item)
        item["form"] = volume.form_values(item, units)
    return {
        "id": session.id,
        "date": session.week.week_start + timedelta(days=session.day_index),
        "day_index": session.day_index,
        "position": session.position,
        "kind": session.kind,
        "kind_label": KIND_LABELS[session.kind],
        "focus": session.focus,
        "status": session.status,
        "planned_effort": session.planned_effort,
        "summary": board.session_summary(session.kind, items, units),
        "exercises": items,
        "distance_meters": sum(i["distance_meters"] or 0 for i in items) or None,
        "duration_seconds": sum((i["duration_seconds"] or 0) * (i["sets"] or 1) for i in items) or None,
        "matched_activity_id": session.matched_activity_id,
        "has_log": any(i["logged"] for i in items),
        "matched": None,
        "suggestion": None,
    }


def _week_sessions(db, week_start, units):
    week = db.query(CoachWeek).filter_by(week_start=week_start).first()
    return [_session_view(s, units) for s in week.sessions] if week else []


# Shared by the Coach panel and the dashboard so both always show the same day.
def today_plan(db, today, units):
    return [s for s in _week_sessions(db, week_start_for(today), units) if s["day_index"] == today.weekday()]


def _week_logged_sets(db, week_start):
    week = db.query(CoachWeek).filter_by(week_start=week_start).first()
    if week is None:
        return []
    return [
        {"muscle_group": item.exercise.muscle_group, "rir": logged.rir, "session_id": session.id}
        for session in week.sessions
        if session.status in TICKED_STATUSES
        for item in session.items
        for logged in item.logged_sets
    ]


# RULE-LOAD-02 + D1: minutes above the estimated threshold, or None when the
# workout has too little second-by-second heart rate to say (D10).
def _z3_minutes(activity, stream, resting_hr, max_hr):
    if stream is None or not stream.stream_data.get("hr"):
        return None
    shown, _note = _hr_quality(activity, stream)
    if not shown:
        return None
    boundary = resting_hr + Z3_BOUNDARY_FRACTION_HRR * (max_hr - resting_hr)
    return analytics.minutes_above(stream.stream_data["time"], stream.stream_data["hr"], boundary)


def _rebalancer_session(session, day_offset, activity, stream, hr_profile):
    """Plain dict for the pure rebalancer; day_offset shifts last week's days negative."""
    # Sets count only while the session stands as done; they're kept in case it's ticked again.
    logged = (
        [(item.exercise.muscle_group, s.rir) for item in session.items for s in item.logged_sets]
        if session.status in TICKED_STATUSES
        else []
    )
    groups = {item.exercise.muscle_group for item in session.items} - {None, "none"}
    return {
        "id": session.id,
        "day_index": session.day_index + day_offset,
        "position": session.position,
        "kind": session.kind,
        "status": session.status,
        "focus": session.focus,
        "planned_effort": session.planned_effort,
        "srpe": activity.session_rpe if activity else None,
        "z3_minutes": _z3_minutes(activity, stream, *hr_profile) if activity else None,
        "minutes": activity.duration_seconds / 60 if activity and activity.duration_seconds else None,
        "muscle_groups": groups,
        "hard_set_groups": {g for g, rir in logged if set_log.is_hard(rir)} - {None, "none"},
        "rated_set_groups": {g for g, rir in logged if rir is not None} - {None, "none"},
    }


def _rebalancer_week(db, week_start):
    """The week plus last week's final days, which still count for spacing."""
    weeks = [(week_start, 0), (week_start - timedelta(days=DAYS_PER_WEEK), -DAYS_PER_WEEK)]
    sessions = []
    for start, offset in weeks:
        week = db.query(CoachWeek).filter_by(week_start=start).first()
        if week is None:
            continue
        sessions += [s for s in week.sessions if offset == 0 or s.day_index >= DAYS_PER_WEEK - rebalancer.LOOKBACK_DAYS]
    activity_ids = [s.matched_activity_id for s in sessions if s.matched_activity_id]
    activities = {a.id: a for a in db.query(Activity).filter(Activity.id.in_(activity_ids))} if activity_ids else {}
    streams = (
        {st.activity_id: st for st in db.query(ActivityStream).filter(ActivityStream.activity_id.in_(activity_ids))}
        if activity_ids
        else {}
    )
    hr_profile = _resolve_hr_profile(db.query(UserSettings).first(), date.today())
    return [
        _rebalancer_session(
            s,
            0 if s.week.week_start == week_start else -DAYS_PER_WEEK,
            activities.get(s.matched_activity_id),
            streams.get(s.matched_activity_id),
            hr_profile,
        )
        for s in sessions
    ]


_CONFLICT_TEXT = {
    ("RULE-REC-02", "cap"): "More than {cap} hard runs this week",
    ("RULE-REC-02", "close"): "Two hard runs less than {runs_h} h apart",
    ("RULE-REC-01", "close"): "{groups} trained hard twice within {muscle_h} h",
    ("RULE-REC-04", "close"): "Hard legs in the {legs_h} h before a hard run",
}
_CONFLICT_VALUES = {
    "cap": rebalancer.MAX_HARD_RUNS_PER_WEEK,
    "runs_h": rebalancer.MIN_HOURS_BETWEEN_HARD_RUNS,
    "muscle_h": rebalancer.MIN_HOURS_SAME_MUSCLE_HARD,
    "legs_h": rebalancer.MIN_HOURS_HARD_LEGS_BEFORE_HARD_RUN,
}


def _day_label(day_index):
    return board.DOW_LABELS[day_index % DAYS_PER_WEEK].title() + (" (last week)" if day_index < 0 else "")


def _runs_between(db, start, end):
    """Imported runs between two local dates (end excluded)."""
    # start_time is UTC; a day of margin each side, then filter on local dates.
    window = (datetime.combine(start - timedelta(days=1), datetime.min.time()), datetime.combine(end + timedelta(days=1), datetime.min.time()))
    runs = db.query(Activity).filter(Activity.activity_type == "Run", Activity.start_time >= window[0], Activity.start_time < window[1])
    return [a for a in runs if start <= a.local_start_time.date() < end]


def _run_distances(db, start, end):
    return [a.distance_meters or 0.0 for a in _runs_between(db, start, end)]


def _usual_run(db, today):
    """#65: your middle run of the last weeks, today included."""
    runs = _runs_between(db, today - timedelta(weeks=USUAL_RUN_WEEKS), today + timedelta(days=1))
    return progression.usual_run([(a.distance_meters, a.duration_seconds) for a in runs])


def _usual_pace(db, today):
    usual = _usual_run(db, today)
    return usual["seconds_per_meter"] if usual else None


def _run_meters(db, start, end):
    return sum(_run_distances(db, start, end))


def _long_run_note(db, week, today_index, units):
    """RULE-PROG-02: only for runs still ahead, so the note can change something."""
    ahead = [
        (sum(item.distance_meters or 0.0 for item in s.items), s.day_index)
        for s in (week.sessions if week else [])
        if s.kind == "run" and s.status == "planned" and s.day_index >= today_index
    ]
    if not ahead:
        return None
    meters, day_index = max(ahead, key=lambda run: run[0])
    day = week.week_start + timedelta(days=day_index)
    longest = max(_run_distances(db, day - timedelta(days=LONG_RUN_WINDOW_DAYS), day), default=0.0)
    pct = progression.long_run_jump(meters, longest)
    if pct is None:
        return None
    return {
        "day": _day_label(day_index),
        "distance": _distance_label(meters, units),
        "pct": _trim2(pct),
        "longest": _distance_label(longest, units),
        "days": LONG_RUN_WINDOW_DAYS,
    }


def _last_workout_date(db, today):
    recent = db.query(Activity).filter(Activity.start_time < datetime.combine(today + timedelta(days=2), datetime.min.time()))
    dates = [a.local_start_time.date() for a in recent.order_by(Activity.start_time.desc()).limit(5)]
    done = db.query(CoachSession).filter(CoachSession.status.in_(("done", "partial")))
    dates += [s.week.week_start + timedelta(days=s.day_index) for s in done]
    dates = [d for d in dates if d <= today]
    return max(dates) if dates else None


# Ease-back scaling (D7) touches training volume only, not mobility or rest.
_EASE_KINDS = ("run", "ride", "gym")


def _easable_items(week, today_index):
    return [
        item
        for s in week.sessions
        if s.status == "planned" and s.kind in _EASE_KINDS and s.day_index >= today_index
        for item in s.items
        if progression.scale_item(_plan_of(item), RETURN_WEEK_FACTORS[0])
    ]


def _distance_label(meters, units):
    value, unit = analytics.convert_distance(meters, units)
    return f"{_trim2(value)} {unit}"


def _distance_inputs(db, week_start, today):
    """RULE-PROG-02 inputs: imported running so far this week, and each of the weeks before."""
    week_end = week_start + timedelta(days=DAYS_PER_WEEK)
    return {
        "so_far_meters": _run_meters(db, week_start, min(week_end, today + timedelta(days=1))),
        "previous_weeks_meters": [
            _run_meters(db, week_start - timedelta(days=DAYS_PER_WEEK * k), week_start - timedelta(days=DAYS_PER_WEEK * (k - 1)))
            for k in range(1, DISTANCE_BASELINE_WEEKS + 1)
        ],
    }


def _progression_view(db, week_start, today, today_index, rebalancer_sessions):
    week = db.query(CoachWeek).filter_by(week_start=week_start).first()
    units = _get_units(db.query(UserSettings).first())

    # RULE-PROG-02: imported runs so far plus planned runs still to come.
    planned_ahead = sum(
        item.distance_meters or 0.0
        for s in (week.sessions if week else [])
        if s.kind == "run" and s.status == "planned" and s.day_index >= today_index
        for item in s.items
    )
    inputs = _distance_inputs(db, week_start, today)
    change = progression.distance_change(inputs["so_far_meters"] + planned_ahead, inputs["previous_weeks_meters"])
    distance = (
        {
            "level": change["level"],
            "pct": _trim2(change["pct"]),
            "this_week": _distance_label(change["this_week_meters"], units),
            "baseline": _distance_label(change["baseline_meters"], units),
        }
        if change
        else None
    )

    # RULE-PROG-04 + D7: offered only for the current week, once, with volume left.
    days_off = progression.break_days(_last_workout_date(db, today), today)
    is_this_week = week_start == week_start_for(today)
    can_ease = bool(week and is_this_week and week.eased_factor is None and _easable_items(week, today_index))
    options = progression.return_options(days_off) if can_ease else []

    # RULE-WEEK-01, by running time.
    items = {s.id: [_plan_of(item) for item in s.items] for s in (week.sessions if week else [])}
    balance = progression.week_balance(rebalancer_sessions, items, _usual_pace(db, today))
    if balance:
        balance["hard_pct"] = _trim2(balance["hard_pct"])
    return {
        "distance": distance,
        "baseline_weeks": DISTANCE_BASELINE_WEEKS,
        "long_run": _long_run_note(db, week, today_index, units),
        "days_off": days_off,
        "return_options": options,
        "eased": round(week.eased_factor * 100) if week and week.eased_factor else None,
        "balance": balance,
    }


def _week_check(db, week_start, today):
    sessions = _rebalancer_week(db, week_start)
    by_id = {s["id"]: s for s in sessions}
    conflicts = [
        {
            "rule": c["rule"],
            "text": _CONFLICT_TEXT[(c["rule"], c["reason"])].format(
                groups=", ".join(c["groups"]).replace("_", " ").capitalize(), **_CONFLICT_VALUES
            ),
            "sessions": [f"{_day_label(by_id[i]['day_index'])} {by_id[i]['focus']}" for i in c["session_ids"]],
        }
        for c in rebalancer.check_week(sessions)
    ]
    this_week = week_start == week_start_for(today)
    # Past weeks are history: nothing left to move into.
    today_index = today.weekday() if this_week else (-1 if week_start > today else DAYS_PER_WEEK)
    skipped = [
        {
            "id": s["id"],
            "label": f"{_day_label(s['day_index'])} {s['focus']}",
            "options": [(d, _day_label(d)) for d in rebalancer.move_options(sessions, s["id"], today_index)],
        }
        for s in sessions
        if s["status"] == "skipped" and s["day_index"] >= 0
    ]
    return {
        "conflicts": conflicts,
        "skipped": skipped,
        "today_index": today_index,
        "sessions": sessions,
        "progression": _progression_view(db, week_start, today, today_index, sessions),
    }


def _activity_view(activity):
    return {
        "id": activity.id,
        "activity_type": activity.activity_type,
        "start_time": activity.local_start_time,
        "distance_meters": activity.distance_meters,
        "duration_seconds": activity.duration_seconds,
    }


def _week_matches(db, week_start):
    """Matcher results for one week, plus the activities they refer to by id."""
    week = db.query(CoachWeek).filter_by(week_start=week_start).first()
    if week is None:
        return {}, {}
    # The weeks either side are included so a Sunday workout can stay with Sunday's session.
    span = timedelta(days=DAYS_PER_WEEK)
    around = db.query(CoachWeek).filter(CoachWeek.week_start.in_([week_start - span, week_start, week_start + span]))
    sessions = [_session_view(s, "metric") for w in around for s in w.sessions]
    # A run logged a day off may belong to this week, and start_time is UTC
    # while matching uses local days, so look two days past each edge.
    window_start = datetime.combine(week_start - timedelta(days=2), datetime.min.time())
    window_end = window_start + timedelta(days=DAYS_PER_WEEK + 4)
    claimed = {
        activity_id
        for (activity_id,) in db.query(CoachSession.matched_activity_id).filter(CoachSession.matched_activity_id.isnot(None))
    }
    activities = [
        _activity_view(a)
        for a in db.query(Activity).filter(
            Activity.start_time >= window_start,
            Activity.start_time < window_end,
            Activity.activity_type.in_([t for types in SESSION_ACTIVITY_TYPES.values() for t in types]),
        )
        if a.id not in claimed
    ]
    return match_sessions(sessions, activities), {a["id"]: a for a in activities}


def _suggestion_prompt(kind, candidates, session_date):
    if kind == "match":
        return "Import matches"
    if kind == "link":
        return "Link this workout?"
    if len(candidates) > 1:
        return "Which workout was this?"
    workout_day = candidates[0]["start_time"].date()
    if workout_day < session_date:
        return "Done a day early?"
    if workout_day > session_date:
        return "Done a day late?"
    return "Was this workout this session?"


# DS-12: a workout the plan didn't include still shows on its day, so two on one day stay two.
def _attach_day_workouts(db, days, sessions, week_start, units):
    offered = {c["id"] for s in sessions if s["suggestion"] for c in s["suggestion"]["candidates"]}
    linked = {
        activity_id
        for (activity_id,) in db.query(CoachSession.matched_activity_id).filter(CoachSession.matched_activity_id.isnot(None))
    }
    for day in days:
        day["workouts"] = []
    # start_time is UTC while days are local, hence a day of margin each side.
    window_start = datetime.combine(week_start - timedelta(days=1), datetime.min.time())
    window_end = window_start + timedelta(days=DAYS_PER_WEEK + 2)
    rows = db.query(Activity).filter(Activity.start_time >= window_start, Activity.start_time < window_end)
    for activity in sorted(rows, key=lambda a: a.start_time):
        local_day = activity.local_start_time.date()
        index = (local_day - week_start).days
        if 0 <= index < DAYS_PER_WEEK and activity.id not in linked and activity.id not in offered:
            days[index]["workouts"].append(
                {
                    "label": board.activity_label(_activity_view(activity), units, local_day),
                    "url": url_for("main.activity_detail", activity_id=activity.id, **{"from": "coach", "week": week_start.isoformat()}),
                }
            )


def _attach_matches(db, sessions, week_start, units):
    results, activities = _week_matches(db, week_start)
    for session in sessions:
        result = results.get(session["id"])
        if result:
            candidates = [activities[i] for i in result["activity_ids"]]
            session["suggestion"] = {
                "prompt": _suggestion_prompt(result["kind"], candidates, session["date"]),
                "action": "Link" if result["kind"] == "link" else "Confirm",
                "candidates": [
                    {"id": a["id"], "label": board.activity_label(a, units, session["date"])} for a in candidates
                ],
            }

    matched_ids = [s["matched_activity_id"] for s in sessions if s["matched_activity_id"]]
    matched = {a.id: a for a in db.query(Activity).filter(Activity.id.in_(matched_ids))} if matched_ids else {}
    for session in sessions:
        activity = matched.get(session["matched_activity_id"])
        if activity is not None:
            session["matched"] = {
                "label": board.activity_label(_activity_view(activity), units, session["date"]),
                "url": url_for("main.activity_detail", activity_id=activity.id, **{"from": "coach", "week": week_start.isoformat()}),
                "effort": _effort_view(activity),
            }


def _next_position(db, week_id, day_index):
    highest = (
        db.query(func.max(CoachSession.position))
        .filter(CoachSession.week_id == week_id, CoachSession.day_index == day_index)
        .scalar()
    )
    return 0 if highest is None else highest + 1


_THREAD_NOTES = {
    "pending": "Preview on the board",
    "accepted": "Applied",
    "undone": "Undone",
    "discarded": "Discarded",
    "stale": "Not applied: the week changed",
}


def _preview_week(proposal):
    """The week to open to see a waiting preview: the one it was asked from, or the first it changes."""
    if proposal.before or proposal.after or not proposal.other_weeks:
        return proposal.week.week_start
    return date.fromisoformat(min(proposal.other_weeks))


# DS-29: the plan button has done its job once sessions the coach added are on
# this week's board; removing or undoing them all offers it again.
def _planned_by_coach(db, week_start):
    added = set()
    for proposal in db.query(CoachProposal).filter_by(status="accepted"):
        if proposal.week.week_start == week_start:
            before = proposal.before or {}
        else:
            before = (proposal.other_weeks or {}).get(week_start.isoformat(), {}).get("before", {})
        added.update(int(key) for key, state in before.items() if state is None)
    if not added:
        return False
    on_board = db.query(CoachSession.id).join(CoachWeek).filter(CoachWeek.week_start == week_start, CoachSession.id.in_(added))
    return on_board.first() is not None


def _ghost_view(state, units):
    return {
        "kind": state["kind"],
        "kind_label": KIND_LABELS[state["kind"]],
        "focus": state["focus"],
        "summary": board.session_summary(state["kind"], state["items"], units),
        "planned_effort": state["planned_effort"],
    }


# D3: a pending proposal shows in place — what it changes faded, what it would
# become dashed beside it — with the reason and the exact changes above.
def _coach_view(db, week_start, sessions, days, units):
    week = db.query(CoachWeek).filter_by(week_start=week_start).first()
    conversation = _active_conversation(db)
    proposals = list(week.proposals) if week else []
    latest = proposals[-1] if proposals else None
    pending = next((p for p in proposals if p.status == "pending"), None)
    before, after = (pending.before, pending.after) if pending else ({}, {})
    if pending is None:
        # AC-20: a draft asked from another week shows here too, with its Accept.
        for waiting in db.query(CoachProposal).filter_by(status="pending"):
            part = (waiting.other_weeks or {}).get(week_start.isoformat())
            if part:
                pending, before, after = waiting, part["before"], part["after"]
    if pending:
        changed = {int(k) for k in before}
        for session in sessions:
            if session["id"] in changed:
                session["ghost"] = "remove"
        for day in days:
            day["ghosts"] = [
                _ghost_view(state, units)
                for state in sorted((s for s in after.values() if s), key=lambda s: s["position"])
                if state["day_index"] == day["index"]
            ]
    applied = latest if latest is not None and _undoable(db, latest) else None
    return {
        "working": _working().snapshot(),
        "pending": pending,
        "thread": [
            {
                "id": p.id,
                "request": p.request,
                "reply": p.reply,
                "note": _THREAD_NOTES.get(p.status),
                # DS-30: a waiting preview opens from the chat, in whichever week it changes.
                "preview_url": _board_url(_preview_week(p)) if p.status == "pending" else None,
                "preview_here": p.status == "pending" and _preview_week(p) == week_start,
                "steps": p.steps or [],
                # AC-17: option buttons only while the coach is still waiting.
                "options": p.question["options"] if p.question and p.resume else [],
                "ask_url": url_for("coach.ask_coach", week=p.week.week_start.isoformat()),
                # DS-10: Undo lives beside the answer it undoes, so no card has to stay on the board.
                "undo_id": p.id if applied is not None and p.id == applied.id else None,
                # #43: the chat is the same on every week, so a message from another week says which.
                "week_label": None if p.week.week_start == week_start else f"Week of {p.week.week_start:%b %d}",
            }
            for p in (conversation.proposals if conversation else [])
        ],
    }


# --- goal (UC-17, AC-21): the app's own questions, never a model call -----------------


def _current_goal(db):
    return db.query(CoachGoal).filter_by(replaced=False).order_by(CoachGoal.id.desc()).first()


def goal_strip(db, today):
    """The goal line shown outside the Coach page (phone Today, DS-16)."""
    goal = _current_goal(db)
    if goal is None:
        return None
    return {
        "summary": goal.summary,
        "ends_on": goal.ends_on,
        "block": goals.block(goal.starts_on, goal.ends_on, today),
    }


def _goal_facts(goal, today):
    """The goal as the coach is told it (AC-22); None when there isn't one."""
    if goal is None:
        return None
    return {
        "summary": goal.summary,
        "bigger": goal.bigger,
        "starts_on": goal.starts_on.isoformat(),
        "ends_on": goal.ends_on.isoformat() if goal.ends_on else None,
        "block": goals.block(goal.starts_on, goal.ends_on, today),
    }


def _setup_known(db, profile):
    return {
        "goal": profile.goal if profile else None,
        "runs_per_week": profile.runs_per_week if profile else None,
        "gym_days_per_week": profile.gym_days_per_week if profile else None,
        "has_runs": db.query(Activity.id).filter(Activity.activity_type == "Run").first() is not None,
    }


def _goal_view(db, today, units):
    goal = _current_goal(db)
    profile = db.query(TrainingProfile).first()
    answers = dict(goal.answers or {}) if goal else {}
    asking = goal is None or goal.setup_open
    question = goals.next_question(answers, _setup_known(db, profile)) if asking else None
    block = goals.block(goal.starts_on, goal.ends_on, today) if goal else None
    skipped = [q for q, value in answers.items() if value is None and q != "focus_weeks"]
    return {
        "state": "none" if goal is None else "ended" if block and block["ended"] else "set",
        "summary": goal.summary if goal else None,
        "bigger": goal.bigger if goal else None,
        "ends_on": goal.ends_on if goal else None,
        "block": block,
        "question": question,
        # The last screen of setup: what the coach will work from.
        "review": goal is not None and goal.setup_open and question is None,
        "skipped": len(skipped),
        "has_workouts": db.query(Activity.id).first() is not None,
        "profile": profile,
        "usual_run": _distance_label(profile.usual_run_meters, units) if profile and profile.usual_run_meters else None,
        "distance_unit": analytics.convert_distance(0.0, units)[1],
        "min_date": today.isoformat(),
    }


def _back_to_board(today):
    try:
        week_start = board.parse_week_param(request.form.get("week"), today)
    except ValueError:
        week_start = week_start_for(today)
    return redirect(_board_url(week_start), code=303)


def _profile_row(db):
    profile = db.query(TrainingProfile).first()
    if profile is None:
        profile = TrainingProfile()
        db.add(profile)
    return profile


@bp.route("/goal/answers", methods=["POST"])
def answer_goal_question():
    db = get_db()
    today = date.today()
    goal = _current_goal(db)
    profile = db.query(TrainingProfile).first()
    answers = dict(goal.answers or {}) if goal else {}
    expected = goals.next_question(answers, _setup_known(db, profile))
    question = request.form.get("question", "")
    # Only the question on screen: a stale page can't overwrite a later answer.
    if expected is None or question != expected["id"] or (goal is not None and not goal.setup_open):
        abort(400)

    if request.form.get("skip"):
        if expected["required"]:
            abort(400)
        answers[question] = None
    else:
        units = _get_units(db.query(UserSettings).first())
        try:
            value = goals.parse_answer(question, request.form, units, today)
        except ValueError:
            abort(400)
        # Answers are stored as JSON, which has no date.
        answers[question] = value.isoformat() if hasattr(value, "isoformat") else value
        if question == "want":
            if value == "own":
                answers["want_text"] = goals.own_text(request.form)
            goal = CoachGoal(summary=goals.summary(answers), starts_on=today)
            db.add(goal)
        elif question == "race_date":
            goal.ends_on = value
        elif question == "focus_weeks":
            goal.ends_on = goals.focus_end(goal.starts_on, value) if value else None
        elif question == "bigger":
            goal.bigger = value
        elif question == "days":
            target = _profile_row(db)
            target.runs_per_week, target.gym_days_per_week = value["runs"], value["gym"]
        elif question == "usual_run":
            _profile_row(db).usual_run_meters = value
        elif question == "experience":
            target = _profile_row(db)
            for field, years in value.items():
                if years is not None:
                    setattr(target, field, years)
        elif question == "avoid":
            _profile_row(db).avoid = value
    goal.answers = answers
    goal.summary = goals.summary(answers)
    db.commit()
    return _back_to_board(today)


@bp.route("/goal/setup/close", methods=["POST"])
def close_goal_setup():
    db = get_db()
    goal = _current_goal(db)
    if goal is None:
        abort(400)
    goal.setup_open = False
    db.commit()
    return _back_to_board(date.today())


@bp.route("/goal", methods=["POST"])
def edit_goal():
    db = get_db()
    today = date.today()
    goal = _current_goal(db)
    if goal is None:
        abort(404)
    summary = (request.form.get("summary") or "").strip()
    bigger = (request.form.get("bigger") or "").strip()
    raw_end = (request.form.get("ends_on") or "").strip()
    try:
        ends_on = date.fromisoformat(raw_end) if raw_end else None
    except ValueError:
        abort(400)
    if not summary or len(summary) > goals.MAX_TEXT or len(bigger) > goals.MAX_TEXT or (ends_on and ends_on < today):
        abort(400)
    goal.summary, goal.bigger, goal.ends_on = summary, bigger or None, ends_on
    # The words are the user's now; setup answers no longer rewrite them.
    goal.answers = {**(goal.answers or {}), "want": "own", "want_text": summary}
    db.commit()
    return _back_to_board(today)


# When a block has ended: the old goal is kept as history and setup starts again.
@bp.route("/goal/next", methods=["POST"])
def next_goal():
    db = get_db()
    goal = _current_goal(db)
    if goal is None:
        abort(400)
    goal.replaced = True
    db.commit()
    return _back_to_board(date.today())


def _catalog_entries(db):
    return [
        {
            "slug": e.slug,
            "name": e.name,
            "category": e.category,
            "muscle_group": e.muscle_group,
            "equipment": e.equipment,
            "activity_type": e.activity_type,
        }
        for e in db.query(CoachExercise).filter(CoachExercise.slug.isnot(None))
    ]


# DS-11: the plan is which exercises; these are the only choices a slot can take.
def _attach_exercise_choices(db, session):
    catalog = _catalog_entries(db)
    in_session = [e["slug"] for e in session["exercises"]]
    for item in session["exercises"]:
        item["swap_groups"] = board.exercise_choices(
            catalog, (item["category"],), item["activity_type"], exclude=in_session, good_swaps=library.swaps_for(item["slug"])
        )
    categories = ADDABLE_CATEGORIES.get(session["kind"], ())
    session["add_groups"] = board.exercise_choices(catalog, categories, None, exclude=in_session) if categories else []
    session["log_open"] = request.args.get("log") == "1" or any(
        s["weight"] != "" or s["rir"] != "" for e in session["exercises"] for s in e["logged"]
    )


@bp.route("/")
def board_page():
    db = get_db()
    today = date.today()
    try:
        week_start = board.parse_week_param(request.args.get("week"), today)
    except ValueError:
        abort(400)
    units = _get_units(db.query(UserSettings).first())

    sessions = _week_sessions(db, week_start, units)
    _attach_matches(db, sessions, week_start, units)
    selected_id = request.args.get("session", type=int)
    selected = next((s for s in sessions if s["id"] == selected_id), None)

    this_week = week_start_for(today)
    today_sessions = today_plan(db, today, units)
    week_end = week_start + timedelta(days=DAYS_PER_WEEK - 1)
    days = board.build_week_view(week_start, today, sessions)
    _attach_day_workouts(db, days, sessions, week_start, units)
    coach = _coach_view(db, week_start, sessions, days, units)
    goal = _goal_view(db, today, units)
    plan_week = None
    if (
        goal["state"] == "set"
        and not coach["pending"]
        and not coach["working"]
        and _first_changeable_day(week_start, today) < DAYS_PER_WEEK
        and not _planned_by_coach(db, week_start)
    ):
        started = week_start <= today and today.weekday() > 0
        plan_week = "Plan the rest of this week" if started else "Plan this week"
    if selected:
        _attach_exercise_choices(db, selected)

    return render_template(
        "coach.html",
        days=days,
        coach=coach,
        goal=goal,
        situations=_notes_on(db, week_start),
        plan_week=plan_week,
        week_start=week_start,
        week_number=week_start.isocalendar()[1],
        range_label=f"{week_start:%b %d} – {week_end:%b %d, %Y}",
        prev_url=_board_url(week_start - timedelta(days=DAYS_PER_WEEK)),
        next_url=_board_url(week_start + timedelta(days=DAYS_PER_WEEK)),
        this_week_url=_board_url(this_week),
        is_this_week=week_start == this_week,
        selected=selected,
        templates=[(key, t["focus"]) for key, t in SESSION_TEMPLATES.items()],
        today=today,
        today_sessions=today_sessions,
        hard_sets=hard_sets.weekly_hard_sets(_week_logged_sets(db, week_start)),
        week_check=_week_check(db, week_start, today),
        week_rules={
            **_CONFLICT_VALUES,
            "srpe_hard": rebalancer.SRPE_HARD_MIN,
            "z3_minutes": rebalancer.Z3_MIN_MINUTES_HARD,
        },
        hard_set_max_rir=HARD_SET_MAX_RIR,
        sets_improve_min=SETS_PER_MUSCLE_IMPROVE_MIN,
        sets_maintain_min=SETS_PER_MUSCLE_MAINTAIN_MIN,
        provider_connected=bool(assistant.api_key()),
        user_statuses=USER_STATUSES,
        distance_unit=analytics.convert_distance(0.0, units)[1],
        weight_unit=analytics.convert_weight(0.0, units)[1],
    )


@bp.route("/sessions", methods=["POST"])
def add_session():
    db = get_db()
    template = SESSION_TEMPLATES.get(request.form.get("template", ""))
    if template is None:
        abort(400)
    day_index = _day_index(request.form.get("day_index"))
    try:
        week_start = week_start_for(date.fromisoformat(request.form.get("week_start", "")))
    except ValueError:
        abort(400)

    week = db.query(CoachWeek).filter_by(week_start=week_start).first()
    if week is None:
        week = CoachWeek(week_start=week_start)
        db.add(week)
        db.flush()

    usual = _usual_run(db, date.today())
    exercises = {e.slug: e for e in db.query(CoachExercise).filter(CoachExercise.slug.isnot(None))}
    session = CoachSession(
        week=week,
        day_index=day_index,
        position=_next_position(db, week.id, day_index),
        kind=template["kind"],
        focus=template["focus"],
    )
    for position, item in enumerate(template["items"]):
        session.items.append(
            CoachSessionItem(
                exercise=exercises[item["slug"]],
                position=position,
                sets=item.get("sets"),
                reps=item.get("reps"),
                duration_seconds=item.get("duration_seconds"),
                distance_meters=usual["distance_meters"] if item.get("distance_meters") == USUAL_DISTANCE and usual else None,
            )
        )
    db.add(session)
    db.commit()
    return redirect(_board_url(week_start, session.id), code=303)


# DS-11: tracking sets is optional, so nothing is created until asked. It then
# starts as the plan, set by set, for the user to correct; once anything is
# logged it's never refilled, so what was entered (or removed) stays.
def _fill_logged_sets(session):
    if session.kind != "gym" or any(item.logged_sets for item in session.items):
        return
    for item in session.items:
        for row in set_log.planned_sets(_plan_of(item)):
            item.logged_sets.append(CoachSetLog(**row))


def _get_session(db, session_id):
    session = db.get(CoachSession, session_id)
    if session is None:
        abort(404)
    return session


@bp.route("/sessions/<int:session_id>/move", methods=["POST"])
def move_session(session_id):
    db = get_db()
    session = _get_session(db, session_id)
    day_index = _day_index(request.form.get("day_index"))
    if day_index != session.day_index:
        session.position = _next_position(db, session.week_id, day_index)
        session.day_index = day_index
        db.commit()
    if _is_fetch():
        return "", 204
    return redirect(_board_url(session.week.week_start, session.id), code=303)


@bp.route("/sessions/<int:session_id>/planned-effort", methods=["POST"])
def set_planned_effort(session_id):
    db = get_db()
    session = _get_session(db, session_id)
    value = request.form.get("effort", "")
    if value and value not in PLANNED_EFFORTS:
        abort(400)
    session.planned_effort = value or None
    db.commit()
    if _is_fetch():
        return "", 204
    return redirect(_board_url(session.week.week_start, session.id), code=303)


# RULE-PROG-01: a skipped session moves only to a day the rebalancer allows; the
# same check that offers the day runs again here, so a stale page can't stack it.
@bp.route("/sessions/<int:session_id>/reschedule", methods=["POST"])
def reschedule_session(session_id):
    db = get_db()
    session = _get_session(db, session_id)
    if session.status != "skipped":
        abort(400)
    day_index = _day_index(request.form.get("day_index"))
    week_start = session.week.week_start
    check = _week_check(db, week_start, date.today())
    allowed = rebalancer.move_options(check["sessions"], session.id, check["today_index"])
    if day_index not in allowed:
        abort(400)
    session.position = _next_position(db, session.week_id, day_index)
    session.day_index = day_index
    session.status = "planned"
    db.commit()
    return redirect(_board_url(week_start, session.id), code=303)


def _week_or_404(db, raw):
    try:
        week_start = date.fromisoformat(raw)
    except ValueError:
        abort(404)
    week = db.query(CoachWeek).filter_by(week_start=week_start).first()
    if week is None:
        abort(404)
    return week


# D7: scale the rest of the week's planned volume by the factor you picked,
# keeping each changed value so undo can put it back exactly (AC-10).
@bp.route("/weeks/<week>/ease", methods=["POST"])
def ease_week(week):
    db = get_db()
    coach_week = _week_or_404(db, week)
    try:
        factor = float(request.form.get("factor", ""))
    except ValueError:
        abort(400)
    if factor not in RETURN_WEEK_FACTORS:
        abort(400)
    check = _week_check(db, coach_week.week_start, date.today())
    if not check["progression"]["return_options"]:
        abort(400)
    snapshot = {}
    for item in _easable_items(coach_week, check["today_index"]):
        changes = progression.scale_item(_plan_of(item), factor)
        snapshot[str(item.id)] = {field: getattr(item, field) for field in changes}
        for field, value in changes.items():
            setattr(item, field, value)
    coach_week.eased_factor = factor
    coach_week.eased_snapshot = snapshot
    db.commit()
    return redirect(_board_url(coach_week.week_start), code=303)


@bp.route("/weeks/<week>/ease/undo", methods=["POST"])
def undo_ease(week):
    db = get_db()
    coach_week = _week_or_404(db, week)
    if coach_week.eased_factor is None:
        abort(400)
    for item_id, values in (coach_week.eased_snapshot or {}).items():
        item = db.get(CoachSessionItem, int(item_id))
        if item is None:
            continue
        eased = progression.scale_item({**_plan_of(item), **values}, coach_week.eased_factor)
        for field, original in values.items():
            # A value that no longer equals the eased one was changed since: it's the user's now.
            if getattr(item, field) == eased.get(field):
                setattr(item, field, original)
    coach_week.eased_factor = None
    coach_week.eased_snapshot = None
    db.commit()
    return redirect(_board_url(coach_week.week_start), code=303)


# --- coach proposals (step 7) ------------------------------------------------------


def _first_changeable_day(week_start, today):
    """Days before this index are history; 7 means the whole week is."""
    if week_start == week_start_for(today):
        return today.weekday()
    return 0 if week_start > today else DAYS_PER_WEEK


def _exercise_key(exercise):
    return exercise.slug or f"custom:{exercise.id}"


def _session_state(session):
    return {
        "id": session.id,
        "day_index": session.day_index,
        "position": session.position,
        "kind": session.kind,
        "focus": session.focus,
        "status": session.status,
        "planned_effort": session.planned_effort,
        "locked": bool(session.matched_activity_id or session.checkins or any(i.logged_sets for i in session.items)),
        "items": [
            {"id": item.id, "position": item.position, "exercise": _exercise_key(item.exercise), **_plan_of(item)}
            for item in session.items
        ],
    }


def _week_state(week, today):
    return {
        "today_index": _first_changeable_day(week.week_start, today),
        "sessions": [_session_state(s) for s in week.sessions],
    }


def _catalog(db):
    return {
        e.slug: {k: getattr(e, k) for k in ("name", "category", "muscle_group", "equipment", "activity_type")}
        for e in db.query(CoachExercise).filter(CoachExercise.slug.isnot(None)).order_by(CoachExercise.slug)
    }


def _current(db, week, ids):
    """The board now, for the sessions a proposal touches (JSON keys are strings)."""
    sessions = {s.id: s for s in week.sessions} if week is not None else {}
    return {str(i): (_session_state(sessions[int(i)]) if int(i) in sessions else None) for i in ids}


def _exercise_for(db, key):
    if key.startswith("custom:"):
        return db.get(CoachExercise, int(key.split(":", 1)[1]))
    return db.query(CoachExercise).filter_by(slug=key).one()


# Writes sessions back exactly as recorded, ids included, so an undone removal
# comes back as the same row. Only planned sessions with nothing logged are ever
# recorded (the tools refuse the rest), so no logged sets or check-ins are lost.
def _write_states(db, week, states):
    # Exercise lookups would otherwise flush a recreated row before it's filled in.
    with db.no_autoflush:
        for key, state in states.items():
            _write_state(db, week, int(key), state)


def _write_state(db, week, session_id, state):
    session = db.get(CoachSession, session_id)
    if state is None:
        if session is not None:
            db.delete(session)
        return
    if session is None:
        session = CoachSession(id=session_id, week=week)
        db.add(session)
    for field in ("day_index", "position", "kind", "focus", "status", "planned_effort"):
        setattr(session, field, state[field])
    items = {item.id: item for item in session.items}
    for item_state in state["items"]:
        item = items.pop(item_state["id"], None)
        if item is None:
            item = CoachSessionItem(id=item_state["id"])
            session.items.append(item)
        item.position = item_state["position"]
        item.exercise = _exercise_for(db, item_state["exercise"])
        for field in ("sets", "reps", "duration_seconds", "distance_meters"):
            setattr(item, field, item_state[field])
    for leftover in items.values():
        session.items.remove(leftover)


def _create_new_sessions(db, week, before, after):
    """Sessions the coach added carry negative ids until accepted. They're created
    here with real ids, and the maps come back rewritten with them so undo removes
    exactly these rows."""
    before, after = dict(before), dict(after)
    with db.no_autoflush:
        for key in [k for k in after if int(k) < 0]:
            state = after.pop(key)
            before.pop(key)
            session = CoachSession(week=week, **{f: state[f] for f in ("day_index", "position", "kind", "focus", "status", "planned_effort")})
            for item in state["items"]:
                session.items.append(
                    CoachSessionItem(
                        position=item["position"],
                        exercise=_exercise_for(db, item["exercise"]),
                        **{f: item[f] for f in ("sets", "reps", "duration_seconds", "distance_meters")},
                    )
                )
            db.add(session)
            db.flush()
            after[str(session.id)] = _session_state(session)
            before[str(session.id)] = None
    return before, after


def _week_parts(db, proposal):
    """(week or None, week_start, before, after) for every week a proposal changes."""
    parts = [(proposal.week, proposal.week.week_start, proposal.before, proposal.after)]
    for iso, part in (proposal.other_weeks or {}).items():
        start = date.fromisoformat(iso)
        parts.append((db.query(CoachWeek).filter_by(week_start=start).first(), start, part["before"], part["after"]))
    return parts


def _profile_facts(profile):
    if profile is None:
        return {}
    facts = {f: getattr(profile, f) for f in (*coach_profile.FIELDS, "usual_run_meters")}
    return {k: round(v, 2) if isinstance(v, float) else v for k, v in facts.items() if v is not None}


def _proposal_context(db, week, today, units):
    check = _week_check(db, week.week_start, today)
    profile = db.query(TrainingProfile).first()
    return check, {
        "week_start": week.week_start,
        "today": today,
        "units": units,
        "profile": _profile_facts(profile),
        "goal": _goal_facts(_current_goal(db), today),
        "week_check": [f"{c['text']} ({', '.join(c['sessions'])}; {c['rule']})" for c in check["conflicts"]],
        "distance": _distance_inputs(db, week.week_start, today),
        "seconds_per_meter": _usual_pace(db, today),
        "notes": _saved_notes(db, today),
    }


def _saved_notes(db, today):
    """Situation notes that still count, today or later, oldest first."""
    rows = db.query(CoachNote).filter(CoachNote.starts_on.isnot(None), CoachNote.ends_on >= today).order_by(CoachNote.starts_on, CoachNote.id)
    return [_note_view(n) for n in rows]


def _note_view(row):
    return {"text": row.text, "from": row.starts_on.isoformat(), "to": row.ends_on.isoformat()}


def _notes_on(db, week_start):
    """DS-33: the notes of the week on screen, past weeks included."""
    week_end = week_start + timedelta(days=DAYS_PER_WEEK - 1)
    rows = db.query(CoachNote).filter(CoachNote.starts_on <= week_end, CoachNote.ends_on >= week_start).order_by(CoachNote.starts_on, CoachNote.id)
    return [{"id": n.id, "text": n.text, "dates": notes.dates_label(_note_view(n))} for n in rows]


def _week_loader(db, today):
    """Another week for the coach's draft — reading never creates a week."""

    def load_week(week_start):
        found = db.query(CoachWeek).filter_by(week_start=week_start).first()
        state = _week_state(found, today) if found else {"today_index": _first_changeable_day(week_start, today), "sessions": []}
        return {"state": state, "rebalancer": _rebalancer_week(db, week_start)}

    return load_week


def _history_loader(db):
    """get_history's rows for a range of local dates (end included), as plain dicts."""

    def load_history(start, end):
        # start_time is UTC; a day of margin each side, then filter on local dates.
        window = (datetime.combine(start - timedelta(days=1), datetime.min.time()), datetime.combine(end + timedelta(days=2), datetime.min.time()))
        found = db.query(Activity).filter(Activity.start_time >= window[0], Activity.start_time < window[1])
        activities = [
            {
                "date": a.local_start_time.date(),
                "type": a.activity_type,
                "distance_meters": a.distance_meters,
                "duration_seconds": a.duration_seconds,
                "session_rpe": a.session_rpe,
            }
            for a in found
        ]
        weeks = db.query(CoachWeek).filter(CoachWeek.week_start >= week_start_for(start), CoachWeek.week_start <= end)
        sessions, logged_sets = [], []
        for week in weeks:
            for s in week.sessions:
                day = week.week_start + timedelta(days=s.day_index)
                sessions.append({"date": day, "kind": s.kind, "focus": s.focus, "status": s.status})
                logged_sets += [
                    {"date": day, "muscle_group": item.exercise.muscle_group, "rir": logged.rir, "session_id": s.id}
                    for item in s.items
                    for logged in item.logged_sets
                    if s.status in TICKED_STATUSES
                ]
        return {"activities": activities, "sessions": sessions, "logged_sets": logged_sets}

    return load_history


RESEARCH_RULES = Path(__file__).resolve().parents[2] / "research" / "training-rules.md"


def _research():
    """The research file, read per request so an updated file counts at once.
    Missing or unreadable: no rules, so every search answers "not covered"."""
    try:
        return rules.parse(Path(current_app.config.get("RESEARCH_RULES") or RESEARCH_RULES).read_text(encoding="utf-8"))
    except OSError:
        return None


class _Working:
    """The coach request in progress, if any, so a page opened mid-request can show it
    and a second request can't replace the first. Kept in memory on purpose: a restart
    ends any request, so this can never go stale."""

    def __init__(self):
        self._lock = threading.Lock()
        self._current = None

    def start(self, message, week_start):
        with self._lock:
            if self._current is not None:
                return False
            self._current = {"request": message, "week": week_start.isoformat(), "steps": [], "plan": []}
            return True

    def note(self, event):
        with self._lock:
            if self._current is None:
                return
            if event["type"] == "step":
                self._current["steps"].append(event["text"])
            elif event["type"] == "plan":
                self._current["plan"] = event["steps"]

    def finish(self):
        with self._lock:
            self._current = None

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._current)


def _working():
    return current_app.extensions.setdefault("coach_working", _Working())


# DS-22: on the phone the Coach tab pulses on every page while a request runs,
# so leaving the Coach page never hides that the coach is still working.
@bp.app_context_processor
def coach_busy():
    if current_app.config.get("LAYOUT") != "phone":
        return {}
    return {"coach_busy": _working().snapshot() is not None}


@bp.route("/working")
def coach_working():
    found = _working().snapshot()
    return jsonify({"working": found is not None, **(found or {})})


@bp.route("/weeks/<week>/ask", methods=["POST"])
def ask_coach(week):
    db = get_db()
    message = (request.form.get("message") or "").strip()
    # A browser sends an empty file field when nothing was chosen.
    upload = request.files.get("plan")
    upload = upload if upload is not None and upload.filename else None
    if upload is not None:
        message = f"{message or 'Import this plan'}\n\nAttached: {upload.filename[:MAX_FILE_NAME]}"
    if not message:
        abort(400)
    try:
        week_start = date.fromisoformat(week)
    except ValueError:
        abort(404)
    if week_start.weekday() != 0:
        abort(404)
    chosen = assistant.provider()
    if chosen is None:
        return redirect(_board_url(week_start), code=303)
    working = _working()
    if not working.start(message, week_start):
        abort(409)
    try:
        return _ask_coach(db, message, week_start, chosen, working, upload)
    except BaseException:
        working.finish()
        raise


# Long enough to recognise the file by in the chat.
MAX_FILE_NAME = 80


def _ask_coach(db, message, week_start, chosen, working, upload=None):
    # Read now, while the request is open: a streamed answer runs after it has closed.
    plan = unreadable = None
    if upload is not None:
        try:
            plan = plan_file.read(upload.read(plan_file.MAX_BYTES + 1))
        except plan_file.PlanError as err:
            unreadable = str(err)

    # AC-17: when the coach is waiting on a question, this message is the answer
    # and continues that request, in the week it was asked from.
    waiting_on = _open_question(db)
    resume = None
    if waiting_on is not None:
        resume, waiting_on.resume = waiting_on.resume, None
        if upload is None:
            week_start = waiting_on.week.week_start
        else:
            # A new plan is a new request, not the answer.
            resume = None

    coach_week = db.query(CoachWeek).filter_by(week_start=week_start).first()
    if coach_week is None:
        coach_week = CoachWeek(week_start=week_start)
        db.add(coach_week)
        db.flush()
    # One preview at a time: a new request replaces the one still waiting, in any week.
    # A file that can't be read asks for nothing, so it replaces nothing.
    if not unreadable:
        for waiting in db.query(CoachProposal).filter_by(status="pending"):
            waiting.status = "discarded"
    db.commit()

    today = date.today()
    units = _get_units(db.query(UserSettings).first())
    state = _week_state(coach_week, today)
    catalog = _catalog(db)
    # Read here: a streamed request runs on its own thread, outside the app context.
    research = _research()
    check, context = _proposal_context(db, coach_week, today, units)

    task = "plan_import" if plan or (resume and resume.get("importing")) else "coach"

    def complete(system, messages, tools, on_text=None):
        return assistant.run_task(db, chosen, task, system, messages, tools=tools, on_text=on_text)

    conversation = _active_conversation(db) or CoachConversation()
    history = [
        {"request": p.request, "reply": p.reply, "status": p.status, "week_start": p.week.week_start} for p in conversation.proposals
    ]

    def run(on_event=None):
        steps = []

        def record(event):
            if event["type"] == "step":
                steps.append(event["text"])
            working.note(event)
            on_event(event)

        try:
            readers = {
                "load_week": _week_loader(db, today),
                "rules": research,
                "history": _history_loader(db),
                "goals": {"goal": context["goal"], "profile": context["profile"], "notes": context["notes"]},
            }
            if unreadable:
                result = {"status": "failed", "reply": unreadable, "calls": [], "after": None, "changes": []}
            else:
                result = agent.propose(
                    complete, state, catalog, check["sessions"], message, context, history, readers,
                    on_event=record if on_event else None, resume=resume, plan=plan,
                )
        except ProviderError as err:
            result = {"status": "failed", "reply": str(err), "calls": [], "after": None, "changes": []}
        try:
            _save_proposal(db, coach_week, conversation, message, result, steps or None)
        finally:
            working.finish()

    if "text/event-stream" in request.headers.get("Accept", ""):
        return _event_stream(run, _board_url(week_start))
    run()
    return redirect(_board_url(week_start), code=303)


def _event_stream(run, done_url):
    """Streams one coach request as server-sent events (#43). The request runs in a
    worker thread and hands its events over a queue; this thread only waits on that
    queue, so the database session is never used by both at once. The last event,
    "done", tells the page to fetch the saved board."""
    events = queue.Queue()

    def work():
        try:
            run(events.put)
        finally:
            events.put(None)

    def frames():
        # Started on the first read, once Flask hands this stream its own copy of the
        # request context: the worker then never shares the database session with it.
        # The server always reads the first event, so this runs even if the page has gone.
        threading.Thread(target=work, daemon=True).start()
        while (event := events.get()) is not None:
            yield f"data: {json.dumps(event)}\n\n"
        yield f"data: {json.dumps({'type': 'done', 'url': done_url})}\n\n"

    return Response(stream_with_context(frames()), mimetype="text/event-stream", headers={"Cache-Control": "no-cache"})


def _open_question(db):
    """The proposal whose question the coach is still waiting on, if any."""
    conversation = _active_conversation(db)
    latest = conversation.proposals[-1] if conversation and conversation.proposals else None
    return latest if latest is not None and latest.resume else None


def _save_proposal(db, coach_week, conversation, message, result, steps):
    """Stores one coach request and what came of it, in the conversation it belongs to."""
    before = after = other_weeks = None
    week_start = coach_week.week_start
    if result["status"] == "pending":
        parts = dict(result["weeks"])
        here = parts.pop(week_start.isoformat(), {"before": {}, "after": {}})
        before, after = here["before"], here["after"]
        other_weeks = {iso: {**part, "created_week": False} for iso, part in parts.items()} or None
    db.add(
        CoachProposal(
            week=coach_week,
            conversation=conversation,
            request=message,
            reply=result["reply"],
            # A question is the coach speaking, shown with its options while `resume` is set.
            status="answer" if result["status"] == "asking" else result["status"],
            question={"question": result["question"], "options": result["options"]} if result["status"] == "asking" else None,
            resume=result.get("resume"),
            calls=result["calls"],
            changes=result["changes"],
            before=before,
            after=after,
            other_weeks=other_weeks,
            notes=result.get("notes") or None,
            steps=steps,
        )
    )
    db.commit()


def _active_conversation(db):
    return db.query(CoachConversation).order_by(CoachConversation.id.desc()).first()


@bp.route("/conversations", methods=["POST"])
def new_conversation():
    """New chat (#43): the coach starts without the earlier turns, and a preview
    still waiting belonged to that chat, so it goes too."""
    db = get_db()
    try:
        week_start = date.fromisoformat(request.form.get("week", ""))
    except ValueError:
        abort(400)
    if week_start.weekday() != 0:
        abort(400)
    for waiting in db.query(CoachProposal).filter_by(status="pending"):
        waiting.status = "discarded"
    db.add(CoachConversation())
    db.commit()
    return redirect(_board_url(week_start), code=303)


def _proposal_or_404(db, proposal_id):
    proposal = db.get(CoachProposal, proposal_id)
    if proposal is None:
        abort(404)
    return proposal


def _add_notes(db, wanted):
    added = []
    for note in wanted or []:
        row = CoachNote(text=note["text"], starts_on=date.fromisoformat(note["from"]), ends_on=date.fromisoformat(note["to"]))
        db.add(row)
        db.flush()
        added.append({**note, "id": row.id})
    return added or None


@bp.route("/notes/<int:note_id>/delete", methods=["POST"])
def delete_note(note_id):
    db = get_db()
    note = db.get(CoachNote, note_id)
    if note is None:
        abort(404)
    try:
        week_start = week_start_for(date.fromisoformat(request.form.get("week", "")))
    except ValueError:
        abort(400)
    db.delete(note)
    db.commit()
    return redirect(_board_url(week_start), code=303)


@bp.route("/proposals/<int:proposal_id>/accept", methods=["POST"])
def accept_proposal(proposal_id):
    db = get_db()
    proposal = _proposal_or_404(db, proposal_id)
    if proposal.status != "pending":
        abort(400)
    parts = _week_parts(db, proposal)
    # AC-04: a manual edit since the preview, in any of its weeks, wins; nothing is applied.
    if any(_current(db, week, before) != before for week, _start, before, _after in parts):
        proposal.status = "stale"
    else:
        # AC-20: every week of the draft, or none.
        other_weeks = {}
        for week, start, before, after in parts:
            created = week is None
            if created:
                week = CoachWeek(week_start=start)
                db.add(week)
                db.flush()
            before, after = _create_new_sessions(db, week, before, after)
            _write_states(db, week, after)
            if week is proposal.week:
                proposal.before, proposal.after = before, after
            else:
                other_weeks[start.isoformat()] = {"before": before, "after": after, "created_week": created}
        proposal.other_weeks = other_weeks or None
        proposal.notes = _add_notes(db, proposal.notes)
        proposal.status = "accepted"
    db.commit()
    return redirect(_board_url(proposal.week.week_start), code=303)


@bp.route("/proposals/<int:proposal_id>/discard", methods=["POST"])
def discard_proposal(proposal_id):
    db = get_db()
    proposal = _proposal_or_404(db, proposal_id)
    if proposal.status != "pending":
        abort(400)
    proposal.status = "discarded"
    db.commit()
    return redirect(_board_url(proposal.week.week_start), code=303)


def _undoable(db, proposal):
    return proposal.status == "accepted" and all(_current(db, week, after) == after for week, _start, _before, after in _week_parts(db, proposal))


@bp.route("/proposals/<int:proposal_id>/undo", methods=["POST"])
def undo_proposal(proposal_id):
    db = get_db()
    proposal = _proposal_or_404(db, proposal_id)
    if proposal.status != "accepted":
        abort(400)
    # Once a changed session is used or edited, undo would overwrite your
    # record, so it is no longer offered.
    if _undoable(db, proposal):
        for week, start, before, _after in _week_parts(db, proposal):
            _write_states(db, week, before)
            part = (proposal.other_weeks or {}).get(start.isoformat())
            # A week the accept created goes again, so undo is byte-for-byte (AC-10).
            if part and part["created_week"]:
                db.flush()
                db.refresh(week)
                if not week.sessions and not week.proposals:
                    db.delete(week)
        for note in proposal.notes or []:
            # Already gone when you deleted it yourself.
            if (row := db.get(CoachNote, note["id"])) is not None:
                db.delete(row)
        proposal.status = "undone"
        db.commit()
    return redirect(_board_url(proposal.week.week_start), code=303)


def _settings_url(status):
    return url_for("main.settings_page", ai=status, _anchor="ai")


# AC-01: the key goes straight to the keychain; it is never echoed, logged or
# stored anywhere else, and a failure says so instead of falling back.
@bp.route("/settings/key", methods=["POST"])
def save_key():
    try:
        assistant.keystore().set(request.form.get("api_key", ""))
    except ValueError:
        return redirect(_settings_url("invalid"), code=303)
    except KeystoreUnavailable:
        return redirect(_settings_url("unavailable"), code=303)
    return redirect(_settings_url("saved"), code=303)


@bp.route("/settings/key/delete", methods=["POST"])
def delete_key():
    try:
        assistant.keystore().delete()
    except KeystoreUnavailable:
        return redirect(_settings_url("unavailable"), code=303)
    return redirect(_settings_url("removed"), code=303)


@bp.route("/settings/test", methods=["POST"])
def test_connection():
    chosen = assistant.provider()
    if chosen is None:
        return jsonify(ok=False, message="No API key saved yet.")
    try:
        result = assistant.run_task(
            get_db(), chosen, "connection_test", system=None, messages=[{"role": "user", "content": "Reply with the single word OK."}]
        )
    except ProviderError as err:
        return jsonify(ok=False, message=str(err))
    cost = format_cost(call_cost(result["model"], result["usage"]))
    return jsonify(ok=True, message=f"Connected to {result['model']}. This test cost {cost}.")


@bp.route("/sessions/<int:session_id>/status", methods=["POST"])
def set_status(session_id):
    db = get_db()
    session = _get_session(db, session_id)
    status = request.form.get("status", "")
    if status not in USER_STATUSES:
        abort(400)
    session.status = status
    if status in ("planned", "skipped"):
        # A session that didn't happen can't hold a workout; the matcher can offer it again.
        session.matched_activity_id = None
    db.commit()
    return redirect(_board_url(session.week.week_start, session.id), code=303)


@bp.route("/sessions/<int:session_id>/confirm", methods=["POST"])
def confirm_match(session_id):
    db = get_db()
    session = _get_session(db, session_id)
    activity_id = request.form.get("activity_id", type=int)
    # Re-run the matcher rather than trusting the form: only an activity it
    # currently offers for this session can be confirmed.
    results, _activities = _week_matches(db, session.week.week_start)
    if activity_id is None or activity_id not in results.get(session.id, {}).get("activity_ids", []):
        abort(400)
    if session.status not in TICKED_STATUSES:
        session.status = "done"
    session.matched_activity_id = activity_id
    db.commit()
    return redirect(_board_url(session.week.week_start, session.id), code=303)


@bp.route("/sessions/<int:session_id>/delete", methods=["POST"])
def delete_session(session_id):
    db = get_db()
    session = _get_session(db, session_id)
    week_start = session.week.week_start
    db.delete(session)
    db.commit()
    return redirect(_board_url(week_start), code=303)


@bp.route("/items/<int:item_id>/volume", methods=["POST"])
def edit_volume(item_id):
    db = get_db()
    item = db.get(CoachSessionItem, item_id)
    if item is None:
        abort(404)
    units = _get_units(db.query(UserSettings).first())
    shape = volume.item_shape({**_plan_of(item), "activity_type": item.exercise.activity_type})
    try:
        updates = volume.parse_volume(shape, request.form, units)
    except ValueError:
        abort(400)
    for field, value in updates.items():
        setattr(item, field, value)
    db.commit()
    return redirect(_board_url(item.session.week.week_start, item.session_id), code=303)


@bp.route("/items/<int:item_id>/delete", methods=["POST"])
def delete_item(item_id):
    db = get_db()
    item = db.get(CoachSessionItem, item_id)
    if item is None:
        abort(404)
    # Editing the plan never changes what was logged (plan.md §4).
    if _locked_by_log(item):
        abort(400)
    session = item.session
    db.delete(item)
    db.commit()
    return redirect(_board_url(session.week.week_start, session.id), code=303)


@bp.route("/items/<int:item_id>/swap", methods=["POST"])
def swap_item(item_id):
    db = get_db()
    item = db.get(CoachSessionItem, item_id)
    if item is None:
        abort(404)
    new = db.query(CoachExercise).filter_by(slug=request.form.get("exercise", "")).first()
    # The same limits the coach's swap_exercise has: the matcher pairs by activity type.
    if (
        item.session.status != "planned"
        or _locked_by_log(item)
        or new is None
        or new.id == item.exercise_id
        or new.category != item.exercise.category
        or new.activity_type != item.exercise.activity_type
    ):
        abort(400)
    # Copies of the old exercise's plan would otherwise be logged under the new one.
    item.logged_sets.clear()
    item.exercise = new
    db.commit()
    return redirect(_board_url(item.session.week.week_start, item.session_id), code=303)


@bp.route("/sessions/<int:session_id>/items", methods=["POST"])
def add_item(session_id):
    db = get_db()
    session = _get_session(db, session_id)
    new = db.query(CoachExercise).filter_by(slug=request.form.get("exercise", "")).first()
    if (
        session.status != "planned"
        or new is None
        or new.activity_type is not None
        or new.category not in ADDABLE_CATEGORIES.get(session.kind, ())
    ):
        abort(400)
    # No sets or reps: a volume has to come from the user or a rule, never a default here.
    session.items.append(CoachSessionItem(exercise=new, position=len(session.items)))
    db.commit()
    return redirect(_board_url(session.week.week_start, session.id), code=303)


@bp.route("/sessions/<int:session_id>/log", methods=["POST"])
def start_set_log(session_id):
    db = get_db()
    session = _get_session(db, session_id)
    if session.kind != "gym" or session.status not in TICKED_STATUSES:
        abort(400)
    _fill_logged_sets(session)
    db.commit()
    return redirect(_board_url(session.week.week_start, session.id) + "&log=1", code=303)


def _get_set(db, set_id):
    logged = db.get(CoachSetLog, set_id)
    if logged is None:
        abort(404)
    return logged


@bp.route("/sets/<int:set_id>", methods=["POST"])
def edit_set(set_id):
    db = get_db()
    logged = _get_set(db, set_id)
    units = _get_units(db.query(UserSettings).first())
    try:
        updates = set_log.parse_set(_log_kind(logged.item), request.form, units)
    except ValueError:
        abort(400)
    for field, value in updates.items():
        setattr(logged, field, value)
    db.commit()
    session = logged.item.session
    return redirect(_board_url(session.week.week_start, session.id), code=303)


@bp.route("/sets/<int:set_id>/delete", methods=["POST"])
def delete_set(set_id):
    db = get_db()
    logged = _get_set(db, set_id)
    item = logged.item
    item.logged_sets.remove(logged)
    for number, remaining in enumerate(item.logged_sets, start=1):
        remaining.set_number = number
    db.commit()
    return redirect(_board_url(item.session.week.week_start, item.session_id), code=303)


@bp.route("/items/<int:item_id>/sets", methods=["POST"])
def add_set(item_id):
    db = get_db()
    item = db.get(CoachSessionItem, item_id)
    if item is None:
        abort(404)
    if volume.item_shape(_plan_of(item)) not in ("sets_reps", "sets_seconds"):
        abort(400)
    # An extra set usually repeats the last one; how hard it felt is the user's
    # call each time, so reps in reserve starts blank.
    last = item.logged_sets[-1] if item.logged_sets else None
    item.logged_sets.append(
        CoachSetLog(
            set_number=len(item.logged_sets) + 1,
            reps=last.reps if last else item.reps,
            duration_seconds=last.duration_seconds if last else item.duration_seconds,
            weight_kg=last.weight_kg if last else None,
        )
    )
    db.commit()
    return redirect(_board_url(item.session.week.week_start, item.session_id), code=303)
