"""Your whole Apple Health history on the phone, not only recent workouts (#53).

iOS 27 lets you share only the past 30 days. HealthKit then leaves the rest out
without an error, and a saved anchor never brings it, even once you share
everything: the app has to read from the start again."""

from datetime import datetime, timezone

import pytest

from app import create_app
from app.models import Activity, HealthSyncState

from simulated_export import Workout
from simulated_healthkit import FakeHealthKit
from test_health_sync import NOW, _rows, _sync

OLD = Workout("Run", datetime(2024, 3, 2, 8, 0), 40.0, km=7.0, avg_hr=150.0)
NEWER = Workout("Run", datetime(2026, 11, 20, 8, 0), 30.0, km=5.0, avg_hr=145.0)
SINCE = datetime(2026, 11, 1, 12, tzinfo=timezone.utc).timestamp()


def _starts(factory):
    return [r["start"].year for r in _rows(factory)]


def test_sharing_everything_later_brings_the_older_workouts_once():
    source = FakeHealthKit([OLD, NEWER])
    source.shared_since = SINCE
    sync, factory = _sync(source)
    sync.run()
    assert _starts(factory) == [2026]

    source.shared_since = None
    assert sync.run()["added"] == 1
    assert _starts(factory) == [2024, 2026]

    source.anchors_asked.clear()
    sync.run()
    assert None not in source.anchors_asked


def test_a_sync_from_before_this_version_reads_everything_once_more():
    source = FakeHealthKit([OLD, NEWER])
    sync, factory = _sync(source)
    db = factory()
    db.add(HealthSyncState(anchor=b"2", last_sync_at=datetime(2026, 11, 30)))
    db.commit()

    assert sync.run()["added"] == 2


def test_a_narrower_choice_keeps_what_is_here_and_does_not_start_over():
    source = FakeHealthKit([OLD, NEWER])
    sync, factory = _sync(source)
    sync.run()
    source.shared_since = SINCE
    source.anchors_asked.clear()
    sync.run()

    assert _starts(factory) == [2024, 2026]
    assert None not in source.anchors_asked


def test_a_batch_with_everything_hidden_does_not_end_the_sync():
    olds = [Workout("Run", datetime(2024, 1, 1 + n, 8, 0), 30.0) for n in range(26)]
    source = FakeHealthKit([*olds, NEWER])
    source.shared_since = datetime(2024, 1, 20, tzinfo=timezone.utc).timestamp()
    sync, factory = _sync(source)
    sync.run()

    assert _starts(factory)[-1] == 2026


def test_not_knowing_the_limit_never_stops_a_sync():
    source = FakeHealthKit([OLD])
    sync, factory = _sync(source)

    def broken():
        raise RuntimeError("no answer")

    source.history_limit = broken
    assert sync.run() == {"added": 1, "skipped": 0}


@pytest.fixture()
def phone(engine):
    source = FakeHealthKit([OLD, NEWER])
    app = create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": "phone", "HEALTH_SOURCE": source, "HEALTH_RUNNER": lambda job: job()})
    return app, app.test_client(), source


@pytest.mark.parametrize("url", ["/more", "/activities"])
def test_a_limited_history_says_so_and_where_to_change_it(phone, url):
    app, client, source = phone
    source.shared_since = SINCE
    app.health_sync.run()

    page = client.get(url).get_data(as_text=True)
    assert "since Nov 01, 2026" in page
    assert "Privacy &amp; Security" in page or "Privacy & Security" in page

    source.shared_since = None
    app.health_sync.run()
    assert "since Nov 01, 2026" not in client.get(url).get_data(as_text=True)


def test_the_connect_card_says_to_choose_all_data(phone):
    _app, client, source = phone
    source.authorized = False
    assert "All Recorded Data" in client.get("/dashboard").get_data(as_text=True)


def test_saying_no_on_apples_sheet_is_not_an_error_page(phone):
    _app, client, source = phone
    source.authorized = False

    def denied():
        raise RuntimeError("Authorization is denied")

    source.request_authorization = denied
    assert client.post("/health/connect", data={"next": "/"}).status_code == 302
