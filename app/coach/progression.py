"""How the week compares with the weeks before it — pure code, no advice text.

Distance jumps (RULE-PROG-02), easing back in after a break (RULE-PROG-04 with
decision D7: you choose, the app only offers), and the easy/hard balance of the
week's running time (RULE-WEEK-01).
"""

from math import floor
from statistics import median

from app.coach.rebalancer import effort
from app.training_rules import (
    DISTANCE_INCREASE_BIG_PCT,
    DISTANCE_INCREASE_NOTE_PCT,
    EASY_SHARE_TARGET,
    HARD_RUNS_PER_WEEK,
    LONG_RUN_JUMP_PCT,
    RETURN_BREAK_MIN_DAYS,
    RETURN_WEEK_FACTORS,
)


# RULE-PROG-02
def distance_change(this_week_meters, previous_weeks_meters):
    if not previous_weeks_meters:
        return None
    baseline = sum(previous_weeks_meters) / len(previous_weeks_meters)
    if baseline <= 0:
        return None
    pct = round((this_week_meters - baseline) / baseline * 100, 2)
    if pct > DISTANCE_INCREASE_BIG_PCT:
        level = "big"
    elif pct > DISTANCE_INCREASE_NOTE_PCT:
        level = "jump"
    else:
        level = None
    return {"this_week_meters": this_week_meters, "baseline_meters": round(baseline, 2), "pct": pct, "level": level}


# RULE-PROG-02
def long_run_jump(run_meters, longest_recent_meters):
    """How many percent longer a run is than the longest recent one, or None when that's no news."""
    if not longest_recent_meters:
        return None
    pct = round((run_meters - longest_recent_meters) / longest_recent_meters * 100, 2)
    return pct if pct > LONG_RUN_JUMP_PCT else None


def break_days(last_workout_date, today):
    if last_workout_date is None:
        return None
    return (today - last_workout_date).days


# RULE-PROG-04 + D7
def return_options(days_off):
    if days_off is None or days_off < RETURN_BREAK_MIN_DAYS:
        return []
    return [{"factor": f, "percent": round(f * 100)} for f in RETURN_WEEK_FACTORS]


def scale_item(item, factor):
    """The planned volume to change on one item; reps and weights stay as they are."""
    if item["sets"]:
        return {"sets": max(1, floor(item["sets"] * factor))}
    if item["distance_meters"]:
        return {"distance_meters": round(item["distance_meters"] * factor, 2)}
    if item["duration_seconds"]:
        return {"duration_seconds": round(item["duration_seconds"] * factor)}
    return {}


def usual_run(runs):
    """The middle distance and pace of recent runs, (meters, seconds) each; None
    without any. The middle, so one long run doesn't stretch an ordinary day."""
    runs = [(meters, seconds) for meters, seconds in runs if meters and seconds]
    if not runs:
        return None
    return {
        "distance_meters": max(_HALF_KM, round(median(m for m, _ in runs) / _HALF_KM) * _HALF_KM),
        "seconds_per_meter": median(s / m for m, s in runs),
    }


_HALF_KM = 500.0


def planned_minutes(items, seconds_per_meter):
    """How long a planned run takes: its own time, or its distance at your usual pace."""
    seconds = sum(i["duration_seconds"] or 0 for i in items)
    meters = sum(i["distance_meters"] or 0.0 for i in items if not i["duration_seconds"])
    if meters and not seconds_per_meter:
        return None
    return (seconds + meters * (seconds_per_meter or 0)) / 60 or None


# RULE-WEEK-01, decision D2. A run counts whole, as hard or easy: a hard
# session's warm-up belongs to it, and a planned run has no heart rate yet.
def run_balance(runs):
    """runs: [{"hard": True / False / None (unknown), "minutes": number or None}]"""
    counted = [r for r in runs if r["hard"] is not None and r["minutes"]]
    if not counted:
        return None
    hard = [r["minutes"] for r in counted if r["hard"]]
    total, hard_total = sum(r["minutes"] for r in counted), sum(hard)
    pct, target = round(hard_total / total * 100, 2), round((1 - EASY_SHARE_TARGET) * 100)
    return {
        "runs": len(runs),
        "counted": len(counted),
        "hard": len(hard),
        "minutes": round(total, 2),
        "hard_minutes": round(hard_total, 2),
        "hard_pct": pct,
        "target_pct": target,
        "note": len(hard) > HARD_RUNS_PER_WEEK and pct > target,
    }


def week_balance(sessions, items_by_session, seconds_per_meter):
    """The same split for the board and for the coach's draft (#64). `sessions` are the
    rebalancer's; a done run brings its own minutes, a planned one its items."""
    return run_balance(
        [
            {
                "hard": effort(s)["hard"],
                "minutes": s.get("minutes") or planned_minutes(items_by_session.get(s["id"], ()), seconds_per_meter),
            }
            for s in sessions
            if s["kind"] == "run" and s["day_index"] >= 0 and s["status"] != "skipped"
        ]
    )
