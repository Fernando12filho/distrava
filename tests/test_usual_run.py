"""New running days start from your own recent runs (#65), and the easy/hard
split is measured in running time (#64, decision D2, RULE-WEEK-01)."""

import re
from datetime import datetime, timedelta

import pytest

from app import create_app, training_rules
from app.coach import progression
from app.coach import routes as coach_routes
from app.models import CoachSession

KM = 1000.0


class FrozenWednesday(coach_routes.date):
    @classmethod
    def today(cls):
        return cls(2026, 10, 21)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    monkeypatch.setattr(coach_routes, "date", FrozenWednesday)


@pytest.fixture()
def run_on(make_activity):
    def _run_on(month, day, meters, minutes=30):
        start = datetime(2026, month, day, 7, 0)
        return make_activity(
            activity_type="Run", start_time=start, end_time=start + timedelta(minutes=minutes),
            duration_seconds=minutes * 60, distance_meters=meters, utc_offset_minutes=0, dedup_key=f"Run|{start}",
        )

    return _run_on


def _add_run(client, db_session, day_index=5, effort=None):
    client.post("/coach/sessions", data={"template": "running_day", "day_index": str(day_index), "week_start": "2026-10-19"})
    db_session.expire_all()
    session = db_session.query(CoachSession).order_by(CoachSession.id.desc()).first()
    if effort:
        client.post(f"/coach/sessions/{session.id}/planned-effort", data={"effort": effort})
    return session


def _text(client, path="/coach/"):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", client.get(path).get_data(as_text=True)))


# --- the usual run -----------------------------------------------------------------


def test_the_usual_run_is_the_middle_one_so_a_long_run_does_not_stretch_it():
    usual = progression.usual_run([(5 * KM, 1500), (6 * KM, 1800), (20 * KM, 7200)])

    assert usual == {"distance_meters": 6000.0, "seconds_per_meter": 0.3}


def test_the_usual_distance_is_a_round_number():
    assert progression.usual_run([(6120.0, 1800), (6480.0, 1900)])["distance_meters"] == 6500.0


@pytest.mark.parametrize("runs", [[], [(0.0, 1800)], [(5000.0, 0)]])
def test_no_recent_runs_means_no_usual_run(runs):
    assert progression.usual_run(runs) is None


def test_a_new_running_day_starts_from_your_recent_runs(client, db_session, run_on):
    for day, km in ((5, 5), (8, 6), (11, 18)):
        run_on(10, day, km * KM)

    assert _add_run(client, db_session).items[0].distance_meters == 6000.0


def test_runs_older_than_the_window_do_not_count(client, db_session, run_on):
    assert training_rules.USUAL_RUN_WEEKS == 4
    run_on(9, 22, 12 * KM)  # 29 days before

    assert _add_run(client, db_session).items[0].distance_meters is None


@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_without_recent_runs_the_distance_is_yours_to_fill_in(engine, client, db_session, layout):
    session = _add_run(client, db_session)
    page = create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": layout}).test_client()
    url = f"/coach/?week=2026-10-19&session={session.id}"

    html = page.get(url).get_data(as_text=True)
    assert re.search(r'name="distance" value=""', html)
    assert "None" not in _text(page, url)
    assert "no distance yet" in _text(page, url) and "1 exercise" not in _text(page, url)

    assert page.post(f"/coach/items/{session.items[0].id}/volume", data={"distance": "7"}).status_code == 303
    db_session.expire_all()
    assert session.items[0].distance_meters == 7000.0


# --- easy and hard, by time ----------------------------------------------------------


def _run(hard, minutes):
    return {"hard": hard, "minutes": minutes}


def test_ac_rule_week_01_the_split_is_a_share_of_running_time():
    balance = progression.run_balance([_run(False, 40), _run(True, 30), _run(False, 90)])

    assert balance == {"runs": 3, "counted": 3, "hard": 1, "minutes": 160, "hard_minutes": 30, "hard_pct": 18.75, "target_pct": 20, "note": False}


def test_ac_rule_week_01_one_hard_run_is_never_too_many():
    # The rule plans 1 hard run a week even when that's half of a short week.
    assert progression.run_balance([_run(True, 40), _run(False, 40)])["note"] is False


def test_ac_rule_week_01_two_hard_runs_over_the_share_get_a_note():
    assert progression.run_balance([_run(True, 40), _run(True, 40), _run(False, 60)])["note"] is True


def test_ac_rule_week_01_two_short_hard_runs_in_a_long_week_are_fine():
    assert progression.run_balance([_run(True, 20), _run(True, 20), _run(False, 100), _run(False, 80)])["note"] is False


def test_runs_without_an_effort_or_a_time_are_left_out_and_said_so():
    balance = progression.run_balance([_run(True, 30), _run(None, 40), _run(False, None), _run(False, 60)])

    assert (balance["runs"], balance["counted"], balance["minutes"]) == (4, 2, 90)


def test_nothing_to_measure_is_no_balance():
    assert progression.run_balance([]) is None
    assert progression.run_balance([_run(None, 40), _run(True, None)]) is None


@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_the_week_check_shows_the_share_of_running_time(engine, client, db_session, run_on, layout):
    run_on(10, 11, 10 * KM, minutes=60)  # 6 min/km
    for day, km, effort in ((3, 5, "hard"), (5, 5, "easy"), (6, 15, "easy")):
        session = _add_run(client, db_session, day, effort)
        client.post(f"/coach/items/{session.items[0].id}/volume", data={"distance": str(km)})
    page = create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": layout}).test_client()

    text = _text(page)
    assert "20% of this week's running time is hard, the rest easy." in text
    assert "the research suggests" not in text


def test_too_much_hard_time_is_noted_with_the_research_share(client, db_session, run_on):
    run_on(10, 11, 10 * KM, minutes=60)
    for day, effort in ((3, "hard"), (5, "hard"), (6, "easy")):
        _add_run(client, db_session, day, effort)

    assert "66.67% of this week's running time is hard; the research suggests about 20%, with the rest easy." in _text(client)


def test_a_run_left_out_is_mentioned(client, db_session, run_on):
    run_on(10, 11, 10 * KM, minutes=60)
    _add_run(client, db_session, 3, "easy")
    _add_run(client, db_session, 5)

    assert "Counted from 1 of 2 runs." in _text(client)
