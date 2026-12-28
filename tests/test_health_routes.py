"""Apple Health sync in the phone app (M5 #53, DS-25): connect once, then new
workouts arrive on opening the app, on a pull, or from More → Sync now.

The phone's HealthKit is tests/simulated_healthkit.py; syncs run inline here
(the app runs them on a background thread)."""

import re
from html import unescape
from datetime import datetime

import pytest

from app import create_app
from app.models import Activity, HealthSyncState
from simulated_export import Workout
from simulated_healthkit import FakeHealthKit

RUN = Workout("Run", datetime(2026, 11, 8, 10, 45), 48.5, km=8.03, avg_hr=151.0)
LIFT = Workout("Strength", datetime(2026, 11, 9, 16, 36), 33.0, avg_hr=91.0)


def _app(engine, source, layout="phone"):
    return create_app(
        {"TESTING": True, "ENGINE": engine, "LAYOUT": layout, "HEALTH_SOURCE": source, "HEALTH_RUNNER": lambda job: job()}
    )


@pytest.fixture()
def health():
    return FakeHealthKit([RUN, LIFT], authorized=False)


@pytest.fixture()
def phone(engine, health):
    return _app(engine, health).test_client()


def _connected(phone, health):
    health.authorized = True


# Where there's no Apple Health -------------------------------------------------


def test_without_apple_health_there_is_no_sync(engine):
    client = create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": "phone"}).test_client()

    assert client.get("/health/status").get_json() == {"available": False}
    assert client.post("/health/sync").status_code == 404
    html = client.get("/dashboard").get_data(as_text=True)
    assert "Connect Apple Health" not in html and "data-health-status" not in html


# Connecting ----------------------------------------------------------------------


def test_today_offers_to_connect_apple_health(phone):
    html = phone.get("/dashboard").get_data(as_text=True)

    assert re.search(r'<form[^>]*action="/health/connect"', html)
    assert "Connect Apple Health" in html
    assert "only reads" in html


def test_connecting_asks_then_brings_the_workouts_in(phone, health, db_session):
    response = phone.post("/health/connect")

    assert response.status_code == 302
    assert health.authorized is True
    assert db_session.query(Activity).count() == 2


def test_once_connected_today_shows_when_it_last_synced(phone, health):
    _connected(phone, health)
    phone.post("/health/sync")

    html = phone.get("/dashboard").get_data(as_text=True)

    assert "Connect Apple Health" not in html
    assert re.search(r"data-health-status[^>]*>[^<]*Apple Health", html)


# Syncing -------------------------------------------------------------------------


def test_a_pull_syncs_now(phone, health, db_session):
    _connected(phone, health)

    response = phone.post("/health/sync")

    assert response.get_json()["started"] is True
    assert db_session.query(Activity).count() == 2


def test_opening_the_app_twice_in_a_row_syncs_once(phone, health):
    _connected(phone, health)

    first = phone.post("/health/sync", data={"auto": "1"}).get_json()
    second = phone.post("/health/sync", data={"auto": "1"}).get_json()

    assert (first["started"], second["started"]) == (True, False)


def test_status_says_what_the_last_sync_did(phone, health):
    _connected(phone, health)
    phone.post("/health/sync")

    status = phone.get("/health/status").get_json()

    assert status["connected"] is True
    assert status["running"] is False
    assert status["last_added"] == 2
    assert status["last_error"] is None
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", status["last_sync_at"])


def test_status_before_connecting(phone):
    status = phone.get("/health/status").get_json()

    assert status["connected"] is False
    assert status["last_sync_at"] is None


def test_a_failed_sync_is_told_plainly(phone, health):
    _connected(phone, health)
    health.fail_samples_for = {"uuid-1"}
    phone.post("/health/sync")

    status = phone.get("/health/status").get_json()

    assert status["last_error"] == "HealthKit query failed"


# More ----------------------------------------------------------------------------


def test_after_a_failed_sync_more_shows_what_went_wrong_and_can_copy_it(phone, health):
    _connected(phone, health)
    health.fail_samples_for = {"uuid-0"}
    phone.post("/health/sync")

    html = phone.get("/more").get_data(as_text=True)

    assert re.search(r"data-health-error[^>]*>[^<]*HealthKit query failed", html)
    details = re.search(r"<textarea[^>]*data-health-detail[^>]*>(.*?)</textarea>", html, re.S)
    assert details and "Traceback" in details.group(1) and "in workout_samples" in details.group(1)
    assert re.search(r"<button[^>]*data-copy-health-detail[^>]*>\s*Copy details", html)


def test_after_a_sync_that_never_finished_more_offers_to_try_again(phone, health, db_session):
    # What a sync cut off by the phone leaves behind: started, never finished.
    _connected(phone, health)
    db_session.add(HealthSyncState(sync_started_at=datetime(2026, 12, 4, 18, 0)))
    db_session.commit()

    assert phone.get("/health/status").get_json()["interrupted"] is True
    assert phone.post("/health/sync", data={"auto": "1"}).get_json()["started"] is False
    html = phone.get("/more").get_data(as_text=True)
    assert "last sync didn't finish" in unescape(html)
    assert re.search(r"<button[^>]*data-health-sync[^>]*>\s*Try again", html)

    assert phone.post("/health/sync").get_json()["started"] is True
    assert db_session.query(Activity).count() == 2


def test_more_shows_no_error_details_after_a_good_sync(phone, health):
    _connected(phone, health)
    phone.post("/health/sync")

    html = phone.get("/more").get_data(as_text=True)

    assert "data-health-error" not in html and "data-health-detail" not in html


def test_more_has_apple_health_with_sync_now(phone, health):
    _connected(phone, health)

    html = phone.get("/more").get_data(as_text=True)

    assert "Apple Health" in html
    assert re.search(r"<button[^>]*data-health-sync[^>]*>\s*Sync now", html)


def test_phone_pages_load_the_sync_script_only_with_apple_health(engine, health):
    with_health = _app(engine, health).test_client().get("/dashboard").get_data(as_text=True)
    without = create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": "phone"}).test_client().get("/dashboard").get_data(as_text=True)

    assert "phone-health.js" in with_health
    assert "phone-health.js" not in without
