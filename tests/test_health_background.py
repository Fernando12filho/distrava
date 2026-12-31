"""Apple Health in the background (M5 #54): iOS wakes the app when the watch
saves a workout; the app reads it and tells iOS it's done, every time. Not
telling it three times makes iOS stop waking the app."""

import sys
import threading
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mobile"))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import create_app, health_sync  # noqa: E402
from app.models import Activity, Base, HealthSyncState  # noqa: E402
from simulated_export import Workout  # noqa: E402
from simulated_healthkit import FakeHealthKit  # noqa: E402

RUN = Workout("Run", datetime(2026, 11, 8, 10, 45), 48.5, km=8.03, avg_hr=151.0)
GYM = Workout("Strength", datetime(2026, 11, 9, 18, 0), 60, avg_hr=120.0)


class Phone(FakeHealthKit):
    """Wakes the app when a workout is saved, as an observer query does."""

    def __init__(self, workouts=(), **kwargs):
        super().__init__(workouts, **kwargs)
        self.watchers = []
        self.locked = False
        self.told_done = 0

    def watch_workouts(self, changed):
        self.watchers.append(changed)

    def workouts_since(self, anchor, limit=None):
        if self.locked:
            raise RuntimeError("Protected health data is inaccessible")
        return super().workouts_since(anchor, limit)

    def _done(self):
        self.told_done += 1

    def save(self, workout):
        self.workouts.append(workout)
        for changed in self.watchers:
            changed(self._done)


@pytest.fixture()
def phone():
    return Phone([RUN])


@pytest.fixture()
def sessions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'fitness.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _app(phone, sessions, background=True, runner=lambda job: job()):
    """The app as it starts on the phone, after one ordinary sync."""
    sync = health_sync.HealthSync(phone, sessions, runner=runner)
    sync.start(force=True)
    sync.watch(in_background=lambda: background)
    return sync


def _count(sessions):
    with sessions() as db:
        return db.query(Activity).count()


def test_a_workout_saved_while_the_app_is_in_the_background_is_there_when_you_open_it(phone, sessions):
    _app(phone, sessions)

    phone.save(GYM)

    assert _count(sessions) == 2
    assert phone.told_done == 1


def test_in_the_foreground_the_page_syncs_so_a_wake_only_answers(phone, sessions):
    _app(phone, sessions, background=False)

    phone.save(GYM)

    assert _count(sessions) == 1
    assert phone.told_done == 1


def test_a_locked_phone_leaves_no_error_and_the_next_wake_catches_up(phone, sessions):
    sync = _app(phone, sessions)
    phone.locked = True
    phone.save(GYM)

    assert phone.told_done == 1
    assert sync.status()["last_error"] is None and not sync.status()["interrupted"]

    phone.locked = False
    phone.save(Workout("Run", datetime(2026, 11, 10, 7, 0), 30, km=5.0, avg_hr=140.0))
    assert _count(sessions) == 3


def test_a_background_sync_cut_off_by_ios_does_not_stop_the_next_opening(phone, sessions):
    sync = _app(phone, sessions)
    phone.workouts.append(GYM)
    phone.crash_samples_for = {"uuid-1"}
    phone.crash_with = SystemExit

    with pytest.raises(SystemExit):
        sync.run(background=True)

    assert not sync.status()["interrupted"]


def test_a_sync_that_closed_the_app_is_not_repeated_in_the_background(phone, sessions):
    _app(phone, sessions)
    with sessions() as db:
        db.query(HealthSyncState).one().sync_started_at = datetime(2026, 11, 9, 12, 0)
        db.commit()

    phone.save(GYM)

    assert _count(sessions) == 1
    assert phone.told_done == 1


def test_ios_is_told_in_time_even_when_a_sync_is_slow_and_only_once(phone, sessions, monkeypatch):
    monkeypatch.setattr(health_sync, "BACKGROUND_SECONDS", 0.05)
    waiting, release, told = threading.Event(), threading.Event(), threading.Event()
    threads = []

    def runner(job):
        threads.append(threading.Thread(target=job, daemon=True))
        threads[-1].start()

    sync = _app(phone, sessions)
    sync.runner = runner
    phone.workouts_since = lambda *args: (waiting.set(), release.wait(5), ([], b"1"))[-1]
    calls = []
    phone.watchers[0](lambda: (calls.append(1), told.set()))

    assert waiting.wait(2)
    assert told.wait(2)
    release.set()
    threads[-1].join(5)
    assert calls == [1]
    assert not sync.status()["running"]


def test_the_phone_is_only_watched_once_you_connected(sessions):
    phone = Phone([RUN], authorized=False)
    sync = health_sync.HealthSync(phone, sessions, runner=lambda job: job())

    sync.watch(in_background=lambda: True)
    assert phone.watchers == []

    sync.connect()
    assert len(phone.watchers) == 1
    sync.connect()
    assert len(phone.watchers) == 1


def test_connecting_again_after_permission_was_lost_watches_again(phone, sessions):
    # Restored data on a new install: iOS drops the watch it refused at launch.
    sync = _app(phone, sessions)
    phone.authorized = False

    sync.connect()

    assert len(phone.watchers) == 2


def test_a_page_loaded_in_the_background_does_not_start_an_ordinary_sync(phone, sessions):
    sync = _app(phone, sessions)

    assert sync.start(force=False) is False


def test_a_source_that_cannot_wake_the_app_still_syncs(sessions):
    sync = health_sync.HealthSync(FakeHealthKit([RUN]), sessions, runner=lambda job: job())
    sync.start(force=True)

    sync.watch(in_background=lambda: True)

    assert _count(sessions) == 1


# The page, back on screen --------------------------------------------------------


def test_coming_back_shows_what_arrived_in_the_background(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from werkzeug.serving import make_server

    phone, in_background = Phone([RUN]), {"now": False}
    app = create_app({"TESTING": True, "DATABASE_URL": f"sqlite:///{tmp_path / 'f.db'}", "LAYOUT": "phone", "HEALTH_SOURCE": phone})
    app.health_sync.run()
    app.health_sync.watch(in_background=lambda: in_background["now"])
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_api.sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 393, "height": 852})
        page.goto(f"http://127.0.0.1:{server.port}/dashboard", wait_until="networkidle")
        page.evaluate("document.body.style.minHeight = '3000px'; window.scrollTo(0, 500)")

        in_background["now"] = True
        phone.save(GYM)
        phone.save(Workout("Run", datetime(2026, 11, 10, 7, 0), 30, km=5.0, avg_hr=140.0))
        for _ in range(100):
            if phone.told_done == 2 and not app.health_sync.status()["running"]:
                break
            threading.Event().wait(0.05)
        in_background["now"] = False
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

        page.wait_for_selector("[data-health-status]:has-text('2 new workouts')", timeout=4000)
    server.shutdown()


def test_a_page_without_the_sync_line_does_not_reload_itself(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from werkzeug.serving import make_server

    app = create_app({"TESTING": True, "DATABASE_URL": f"sqlite:///{tmp_path / 'f.db'}", "LAYOUT": "phone", "HEALTH_SOURCE": Phone([RUN])})
    app.health_sync.run()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_api.sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 393, "height": 852})
        loads = []
        page.on("load", lambda _: loads.append(1))
        page.goto(f"http://127.0.0.1:{server.port}/activities/1", wait_until="networkidle")
        assert page.locator("[data-health-status]").count() == 0
        page.wait_for_timeout(1500)
    server.shutdown()
    assert loads == [1]
