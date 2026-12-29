"""A gym session's page (#79, DS-27): only the numbers a lift has, and its heart
rate over time when there are enough readings to draw it."""

import re
import threading
from datetime import datetime, timedelta

import pytest

from app import create_app
from app.models import ActivityStream

START = datetime(2026, 11, 9, 21, 36)
MINUTES = 33


@pytest.fixture(params=["desktop", "phone"])
def page(request, engine):
    client = create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": request.param}).test_client()
    return lambda activity: client.get(f"/activities/{activity.id}").get_data(as_text=True)


@pytest.fixture()
def session(db_session, make_activity):
    def make(kind="TraditionalStrengthTraining", every=5, **overrides):
        """A workout with a heart-rate reading every `every` seconds (None: no stream)."""
        fields = dict(
            activity_type=kind, start_time=START, end_time=START + timedelta(minutes=MINUTES), duration_seconds=MINUTES * 60,
            distance_meters=0.0, avg_hr=110.0, max_hr=140.0, elevation_gain_meters=None, dedup_key=kind,
        )
        activity = make_activity(**{**fields, **overrides})
        if every:
            times = list(range(0, MINUTES * 60, every))
            blank = [None] * len(times)
            data = {"time": times, "hr": [100 + t % 40 for t in times], "distance": blank, "lat": blank, "lon": blank, "elevation": blank}
            db_session.add(ActivityStream(activity_id=activity.id, stream_data=data))
            db_session.commit()
        return activity

    return make


def _stats(html):
    return re.findall(r'data-stat="([\w-]+)"', html)


def test_a_lift_shows_only_the_numbers_it_has(page, session):
    assert _stats(page(session())) == ["time", "avg-hr", "max-hr"]


def test_a_lift_without_heart_rate_shows_only_its_time(page, session):
    assert _stats(page(session(every=None, avg_hr=None, max_hr=None))) == ["time"]


def test_a_ride_keeps_its_distance_but_has_no_pace(page, session):
    ride = session("Cycle", distance_meters=20000.0, elevation_gain_meters=80.0)

    assert _stats(page(ride)) == ["distance", "time", "avg-hr", "max-hr", "elev"]


def test_a_run_keeps_all_six_numbers_even_when_one_is_missing(page, session):
    run = session("Run", distance_meters=5000.0, elevation_gain_meters=None)

    assert _stats(page(run)) == ["distance", "time", "pace", "avg-hr", "max-hr", "elev"]


def test_a_lift_with_steady_readings_has_a_heart_rate_chart(page, session):
    html = page(session())

    assert 'id="hrChart"' in html
    assert "initHeartRateChart(" in html
    assert 'id="paceChart"' not in html


def test_a_few_readings_are_not_drawn_as_a_chart(page, session):
    # Common in real exports: one reading every several minutes.
    html = page(session(every=600))

    assert 'id="hrChart"' not in html
    assert "no second-by-second heart rate" in html


def test_without_any_readings_there_is_no_chart(page, session):
    assert 'id="hrChart"' not in page(session(every=None))


def test_a_run_keeps_its_own_charts(page, session):
    html = page(session("Run", distance_meters=5000.0))

    assert "initActivityCharts(" in html
    assert "initHeartRateChart(" not in html


@pytest.mark.parametrize("minutes", [33, 4])
def test_the_chart_draws_the_session_over_its_minutes(tmp_path, minutes):
    sync_api = pytest.importorskip("playwright.sync_api")
    from werkzeug.serving import make_server

    from app.models import Activity

    app = create_app({"TESTING": True, "DATABASE_URL": f"sqlite:///{tmp_path / 'fitness.db'}", "LAYOUT": "phone"})
    db = app.session_factory()
    lift = Activity(
        activity_type="TraditionalStrengthTraining", start_time=START, end_time=START + timedelta(minutes=minutes),
        duration_seconds=minutes * 60, distance_meters=0.0, avg_hr=110.0, max_hr=140.0, source="apple_health", dedup_key="lift",
    )
    db.add(lift)
    db.flush()
    times = list(range(0, minutes * 60, 5))
    data = {"time": times, "hr": [100 + t / 60 for t in times], "distance": [None] * len(times)}
    db.add(ActivityStream(activity_id=lift.id, stream_data=data))
    db.commit()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            tab = browser.new_page(viewport={"width": 393, "height": 852})
            tab.goto(f"http://127.0.0.1:{server.port}/activities/{lift.id}", wait_until="networkidle")
            chart = tab.evaluate(
                "() => { const c = Chart.getChart('hrChart'); return {labels: c.data.labels, bpm: c.data.datasets[0].data,"
                " ticks: c.scales.x.ticks.map((t) => t.label), title: c.options.plugins.tooltip.callbacks.title([{label: c.data.labels.at(-1)}])}; }"
            )
            browser.close()
    finally:
        server.shutdown()

    assert chart["labels"][0] < 1 and minutes - 1 <= chart["labels"][-1] <= minutes
    # Whole beats, rising through the session as the readings do.
    assert all(v == int(v) for v in chart["bpm"])
    assert chart["bpm"] == sorted(chart["bpm"]) and chart["bpm"][0] < 102 and chart["bpm"][-1] >= 98 + minutes
    assert re.fullmatch(r"\d+ min" if minutes >= 10 else r"\d:\d\d", chart["title"])
    assert len(set(chart["ticks"])) == len(chart["ticks"]) > 2
