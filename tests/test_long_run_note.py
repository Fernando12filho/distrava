"""RULE-PROG-02, updated: one run much longer than the longest of the last 30 days
is noted before it happens; the weekly note stays, in softer words."""

import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import create_app, training_rules
from app.coach import progression, rules
from app.coach import routes as coach_routes
from app.models import CoachSession

RESEARCH = (Path(__file__).resolve().parent.parent / "research" / "training-rules.md").read_text()


class FrozenWednesday(coach_routes.date):
    @classmethod
    def today(cls):
        return cls(2026, 10, 21)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    monkeypatch.setattr(coach_routes, "date", FrozenWednesday)


@pytest.fixture()
def run_on(make_activity):
    def _run_on(day, meters):
        start = datetime(2026, *day, 7, 0)
        return make_activity(
            activity_type="Run", start_time=start, end_time=start + timedelta(minutes=40), duration_seconds=2400,
            distance_meters=meters, utc_offset_minutes=0, dedup_key=f"Run|{start.isoformat()}",
        )

    return _run_on


def _plan_run(client, db_session, day_index, meters):
    client.post("/coach/sessions", data={"template": "running_day", "day_index": str(day_index), "week_start": "2026-10-19"})
    db_session.expire_all()
    session = db_session.query(CoachSession).order_by(CoachSession.id.desc()).first()
    session.items[0].distance_meters = meters
    db_session.commit()
    return session


def _text(client):
    html = client.get("/coach/").get_data(as_text=True)
    return re.sub(r"\s+", " ", html)


def test_the_note_starts_above_ten_percent():
    assert training_rules.LONG_RUN_JUMP_PCT == 10
    assert training_rules.LONG_RUN_WINDOW_DAYS == 30
    assert progression.long_run_jump(11000.0, 10000.0) is None
    assert progression.long_run_jump(11100.0, 10000.0) == 11.0


def test_nothing_to_compare_with_means_no_note():
    assert progression.long_run_jump(15000.0, 0.0) is None
    assert progression.long_run_jump(15000.0, None) is None


def test_the_percent_has_at_most_two_decimals():
    assert progression.long_run_jump(10000.0, 7000.0) == 42.86


def test_a_planned_run_much_longer_than_the_last_30_days_is_noted(client, db_session, run_on):
    run_on((10, 11), 14000.0)
    _plan_run(client, db_session, 6, 18000.0)

    text = _text(client)

    assert "Sun's run is 18 km, 28.57% longer than your longest in the last 30 days (14 km)." in text


def test_the_phone_shows_the_same_note(client, engine, db_session, run_on):
    run_on((10, 11), 14000.0)
    _plan_run(client, db_session, 6, 18000.0)
    phone = create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": "phone"}).test_client()

    assert "Sun's run is 18 km, 28.57% longer" in _text(phone)
    assert "Week check all clear" not in _text(phone)


def test_a_longer_run_before_the_30_days_does_not_count(client, db_session, run_on):
    run_on((9, 1), 20000.0)
    run_on((10, 11), 14000.0)
    _plan_run(client, db_session, 6, 18000.0)

    assert "longer than your longest in the last 30 days (14 km)" in _text(client)


@pytest.mark.parametrize("meters", [14000.0, 15400.0])
def test_a_similar_run_has_no_note(client, db_session, run_on, meters):
    run_on((10, 11), 14000.0)
    _plan_run(client, db_session, 6, meters)

    assert "longer than your longest" not in _text(client)


def test_a_run_already_done_or_skipped_is_not_noted(client, db_session, run_on):
    run_on((10, 11), 14000.0)
    session = _plan_run(client, db_session, 6, 18000.0)
    client.post(f"/coach/sessions/{session.id}/status", data={"status": "skipped"})

    assert "longer than your longest" not in _text(client)


def test_the_weekly_note_never_sounds_like_an_alarm(client, db_session, run_on):
    for day in ((10, 7), (10, 14)):
        run_on(day, 10000.0)
    _plan_run(client, db_session, 6, 30000.0)

    text = _text(client)

    assert "More running than usual" in text
    assert "big jump" not in text


@pytest.mark.parametrize(
    "rule_id", ["RULE-REC-06", "RULE-REC-07", "RULE-WEEK-06", "RULE-MOB-04", "RULE-MOB-05", "RULE-MOB-06"]
)
def test_the_approved_rules_can_be_looked_up_by_the_coach(rule_id):
    [match] = rules.search(rules.parse(RESEARCH), rule_id)["matches"]
    assert match["id"] == rule_id
    assert f"| {rule_id} |" in RESEARCH, "missing from the summary table"


@pytest.mark.parametrize(
    "topic, rule_id",
    [("run and lift on the same day", "RULE-REC-06"), ("rest day", "RULE-REC-07"), ("how long to stretch", "RULE-MOB-04")],
)
def test_plain_questions_find_the_new_rules(topic, rule_id):
    assert rule_id in [m["id"] for m in rules.search(rules.parse(RESEARCH), topic)["matches"]]
