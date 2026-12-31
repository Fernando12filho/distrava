"""Apple Health sync that never seems to end (M5 #53).

Reported from the iPhone: sometimes the page says "syncing…" forever, even
with everything already synced. Each test recreates one way that can happen.
"""

import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mobile"))

from distrava.healthkit import HealthKitError, RubiconHealthKit  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import health_sync  # noqa: E402
from app.models import Base  # noqa: E402
from simulated_export import Workout  # noqa: E402
from simulated_healthkit import FakeHealthKit  # noqa: E402

RUN = Workout("Run", datetime(2026, 11, 8, 10, 45), 48.5, km=8.03, avg_hr=151.0)


# The bridge: two questions to HealthKit at the same moment ------------------------


class _Anything:
    """Stands in for any Apple class or object: every method answers another one."""

    def __getattr__(self, name):
        return lambda *args: _Anything()


class _Query(_Anything):
    def alloc(self):
        return self

    def initWithSampleType_predicate_limit_sortDescriptors_resultsHandler_(self, *args):
        self.handler = args[-1]
        return self


class _Store:
    """Answers each question at once, through whichever handler it was given."""

    def executeQuery_(self, query):
        query.handler(None, None, None)

    def getRequestStatusForAuthorizationToShareTypes_readTypes_completion_(self, share, read, handler):
        handler(2, None)


def _bridge():
    kit = RubiconHealthKit.__new__(RubiconHealthKit)
    kit.TIMEOUT = 0.5
    kit.store = _Store()
    kit._block = lambda handler, *types: handler
    kit._bool = kit._long = kit._id = None
    kit._c = lambda name: name
    kit._wrap = lambda ptr: None
    kit._cls = lambda name: _Query() if name == "HKSampleQuery" else _Anything()
    return kit


def test_a_page_asking_for_the_status_does_not_take_the_answer_from_a_running_sync():
    kit = _bridge()

    def meanwhile():
        # The sync thread asks for samples while the page's question is being prepared.
        assert kit._samples("hr", None, lambda s: s) == []
        return set()

    kit._read_types = meanwhile

    assert kit.request_status() == 2


def test_a_reply_that_comes_after_we_stopped_waiting_still_finds_its_handler():
    # HealthKit calls the handler whenever it likes; one that was freed closes the app.
    kit = _bridge()
    kit.TIMEOUT = 0.01
    late = object()

    with pytest.raises(HealthKitError):
        kit._wait(lambda finish, fail, guarded: late)

    assert late in kit._unanswered


# The status: answers even when Apple Health doesn't --------------------------------


def _sync(source, tmp_path, runner=lambda job: job()):
    engine = create_engine(f"sqlite:///{tmp_path / 'fitness.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return health_sync.HealthSync(source, sessionmaker(bind=engine), runner=runner)


def test_the_status_answers_while_apple_health_is_slow(tmp_path):
    source = FakeHealthKit([RUN])
    sync = _sync(source, tmp_path)
    sync.start(force=True)
    release = threading.Event()
    source.needs_authorization = lambda: release.wait(10) and False
    answers = []
    asking = threading.Thread(target=lambda: answers.append(sync.status()), daemon=True)

    started = time.monotonic()
    asking.start()
    asking.join(1)
    waited = time.monotonic() - started
    release.set()
    asking.join(5)

    assert waited < 1


def test_a_failure_while_checking_permission_is_kept_as_the_sync_error(tmp_path):
    source = FakeHealthKit([RUN])

    def no_answer():
        raise RuntimeError("Apple Health didn't answer in time")

    sync = _sync(source, tmp_path)
    source.needs_authorization = no_answer

    assert sync.run()["error"] == "Apple Health didn't answer in time"


@pytest.mark.parametrize("synced_before", [True, False])
def test_the_pages_open_when_apple_health_cannot_say_if_it_is_connected(tmp_path, synced_before):
    source = FakeHealthKit([RUN])
    if synced_before:
        _sync(source, tmp_path).run()

    def no_answer():
        raise RuntimeError("Apple Health didn't answer in time")

    source.needs_authorization = no_answer

    # As after reopening the app: nothing remembered but what the database says.
    assert _sync(source, tmp_path).status()["needs_authorization"] is not synced_before


# The page: a lost answer doesn't leave "syncing…" on screen -------------------------


@pytest.fixture()
def page_and_server(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from werkzeug.serving import make_server

    from app import create_app

    app = create_app(
        {
            "TESTING": True,
            "DATABASE_URL": f"sqlite:///{tmp_path / 'fitness.db'}",
            "LAYOUT": "phone",
            "HEALTH_SOURCE": FakeHealthKit([]),
        }
    )
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser.new_page(viewport={"width": 393, "height": 852}, has_touch=True), f"http://127.0.0.1:{server.port}"
        browser.close()
    server.shutdown()


def test_leaving_the_app_mid_sync_does_not_leave_the_page_syncing_forever(page_and_server):
    page, url = page_and_server
    page.goto(f"{url}/more", wait_until="networkidle")
    page.wait_for_selector("[data-health-status]:has-text('synced just now')")

    # iOS cuts the page's connections when you leave the app: the question
    # after the sync started never gets its answer.
    asked = {"n": 0}

    def cut(route):
        asked["n"] += 1
        route.abort() if asked["n"] == 2 else route.continue_()

    page.route("**/health/status", cut)
    page.tap("[data-health-sync]")
    page.wait_for_selector("[data-health-status]:has-text('syncing…')")
    page.wait_for_selector("[data-health-sync]:has-text('Sync now')")
    assert asked["n"] >= 2

    # You come back to the app; the sync itself finished long ago.
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

    page.wait_for_selector("[data-health-status]:has-text('synced just now')", timeout=4000)


def test_a_sync_that_finished_while_you_were_away_still_shows_its_new_workouts(page_and_server):
    page, url = page_and_server
    page.goto(f"{url}/dashboard", wait_until="networkidle")
    page.wait_for_selector("[data-health-status]:has-text('synced just now')")
    done = '{"connected": true, "running": false, "started": false, "label": "Apple Health · synced just now", "last_sync_at": "later", "last_added": 1, "last_error": null}'
    page.route("**/health/s*", lambda route: route.fulfill(body=done, content_type="application/json"))
    page.evaluate("document.body.style.minHeight = '3000px'; window.scrollTo(0, 500)")

    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

    page.wait_for_selector("[data-health-status]:has-text('1 new workout')", timeout=4000)
