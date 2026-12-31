"""Apple Health on the phone (M5 #53, #54): new workouts arrive without an export.

The phone's HealthKit is replaced by tests/simulated_healthkit.py, which serves
the same workouts tests/simulated_export.py writes into an export; so a synced
workout can be checked against the same workout imported from export.zip.
"""

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import health_sync, parser
from app.models import Activity, ActivityStream, Base, HealthSyncState, UserSettings
from simulated_export import Workout, export_zip
from simulated_healthkit import FakeHealthKit

NOW = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)


def _factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _sync(source, factory=None, now=NOW):
    factory = factory or _factory()
    sync = health_sync.HealthSync(source, factory, now=lambda: now, runner=lambda job: job())
    return sync, factory


def _rows(factory):
    db = factory()
    activities = db.query(Activity).order_by(Activity.start_time).all()
    rows = []
    for a in activities:
        stream = db.query(ActivityStream).filter_by(activity_id=a.id).first()
        rows.append(
            {
                "type": a.activity_type, "start": a.start_time, "end": a.end_time, "duration": a.duration_seconds,
                "distance": round(a.distance_meters, 2), "avg_hr": a.avg_hr, "max_hr": a.max_hr,
                "device": a.source_device, "offset": a.utc_offset_minutes, "dedup": a.dedup_key,
                "stream": stream.stream_data if stream else None,
            }
        )
    db.close()
    return rows


RUN = Workout("Run", datetime(2026, 11, 8, 10, 45), 48.5, km=8.03, avg_hr=151.0)
LIFT = Workout("Strength", datetime(2026, 11, 9, 16, 36), 33.0, avg_hr=91.0)
RUN_WITH_PHONE = Workout("Run", datetime(2026, 11, 4, 17, 37), 35.0, km=6.02, phone_km=6.4)


@pytest.mark.parametrize(
    "code, name",
    [(37, "Run"), (52, "Walk"), (13, "Cycle"), (50, "TraditionalStrengthTraining"),
     (63, "HighIntensityIntervalTraining"), (80, "Cooldown"), (51, "Volleyball"), (999999, "Other")],
)
def test_workout_types_are_named_as_in_an_export(code, name):
    assert health_sync.activity_type(code) == name


def test_a_synced_workout_matches_the_same_workout_from_an_export(tmp_path):
    workouts = [RUN, LIFT, RUN_WITH_PHONE]
    exported = _factory()
    path = tmp_path / "export.zip"
    path.write_bytes(export_zip(workouts).read())
    parser.import_apple_health_zip(path, exported())

    sync, synced = _sync(FakeHealthKit(workouts))
    sync.run()

    assert _rows(synced) == _rows(exported)


def test_workouts_already_imported_from_an_export_are_not_added_again(tmp_path):
    factory = _factory()
    path = tmp_path / "export.zip"
    path.write_bytes(export_zip([RUN, LIFT]).read())
    parser.import_apple_health_zip(path, factory())

    sync, _ = _sync(FakeHealthKit([RUN, LIFT]), factory)
    result = sync.run()

    assert result == {"added": 0, "skipped": 2}
    assert len(_rows(factory)) == 2


def test_the_same_workout_from_another_device_is_not_added_twice():
    # The phone logs the run too, a few seconds off: same type, overlapping time.
    phone_copy = Workout("Run", RUN.start + timedelta(seconds=40), 47.0, km=8.2, device="Runner’s iPhone", avg_hr=None)

    sync, factory = _sync(FakeHealthKit([RUN, phone_copy]))
    result = sync.run()

    assert result == {"added": 1, "skipped": 1}
    assert _rows(factory)[0]["device"] == RUN.device


def test_samples_are_fetched_only_for_new_workouts(tmp_path):
    factory = _factory()
    path = tmp_path / "export.zip"
    path.write_bytes(export_zip([RUN]).read())
    parser.import_apple_health_zip(path, factory())
    source = FakeHealthKit([RUN, LIFT])

    _sync(source, factory)[0].run()

    assert source.samples_asked == ["uuid-1"]


def test_the_next_sync_asks_only_for_what_is_new():
    source = FakeHealthKit([RUN])
    sync, factory = _sync(source)
    sync.run()
    source.workouts.append(LIFT)
    source.anchors_asked.clear()

    result = sync.run()

    # The last question is the one that finds nothing more.
    assert source.anchors_asked == [b"1", b"2"]
    assert result == {"added": 1, "skipped": 0}


def test_the_anchor_lives_in_the_database():
    # Replacing the database (bringing your history over) starts the sync afresh,
    # which is right: duplicates are skipped either way.
    source = FakeHealthKit([RUN])
    sync, factory = _sync(source)
    sync.run()

    db = factory()
    assert db.query(HealthSyncState).one().anchor == b"1"


def test_a_failed_sync_keeps_its_place_and_the_next_one_finishes_the_job():
    source = FakeHealthKit([RUN, LIFT])
    source.fail_samples_for = {"uuid-1"}
    sync, factory = _sync(source)

    result = sync.run()

    assert result["error"] == "HealthKit query failed"
    assert sync.status()["last_error"] == "HealthKit query failed"
    # An error the sync caught ends it; only the phone closing the app leaves it unfinished.
    assert sync.status()["interrupted"] is False
    assert factory().query(HealthSyncState).one().anchor is None
    assert len(_rows(factory)) == 1

    source.fail_samples_for = set()
    assert sync.run() == {"added": 1, "skipped": 1}
    assert sync.status()["last_error"] is None
    assert sync.status()["last_error_detail"] is None
    assert len(_rows(factory)) == 2


def test_a_failed_sync_keeps_the_whole_story_and_writes_it_to_the_phone_log(capsys):
    # On the phone the one-line message rarely says where it broke; the
    # traceback does, and the phone's system log only shows what is printed.
    source = FakeHealthKit([RUN])
    source.fail_samples_for = {"uuid-0"}
    sync, _ = _sync(source)

    sync.run()

    detail = sync.status()["last_error_detail"]
    assert detail.startswith("2026-12-01 18:00:00 UTC")
    assert "Traceback" in detail and "in workout_samples" in detail
    assert detail.rstrip().endswith("RuntimeError: HealthKit query failed")
    assert "in workout_samples" in capsys.readouterr().err


def test_the_workout_keeps_the_time_zone_it_happened_in():
    # Exports write every date in the export-time offset (#16); HealthKit keeps
    # each workout's own zone.
    travel = Workout("Run", datetime(2026, 7, 2, 7, 0), 30.0, km=5.0, offset_hours=2)

    sync, factory = _sync(FakeHealthKit([travel]))
    sync.run()

    assert _rows(factory)[0]["offset"] == 120


def test_resting_heart_rate_is_kept_up_to_date():
    readings = [(date(2026, 11, 28) + timedelta(days=n), 54.0 + n % 2) for n in range(4)]

    sync, factory = _sync(FakeHealthKit([], resting=readings))
    sync.run()

    assert factory().query(UserSettings).one().observed_resting_hr in (54, 55)


def test_nothing_is_read_before_you_allow_it():
    source = FakeHealthKit([RUN], authorized=False)
    sync, factory = _sync(source)

    result = sync.run()

    assert result == {"added": 0, "skipped": 0, "error": "not connected"}
    assert source.anchors_asked == []
    assert sync.status()["needs_authorization"] is True


def test_connecting_asks_then_syncs():
    source = FakeHealthKit([RUN], authorized=False)
    sync, factory = _sync(source)

    sync.connect()

    assert sync.status()["needs_authorization"] is False
    assert len(_rows(factory)) == 1


def test_status_says_when_and_what_last_happened():
    sync, _ = _sync(FakeHealthKit([RUN, LIFT]))
    sync.run()

    status = sync.status()

    assert status["running"] is False
    assert status["last_sync_at"] == NOW.replace(tzinfo=None)
    assert status["last_added"] == 2


def test_automatic_syncs_are_spaced_but_a_pull_always_syncs():
    source = FakeHealthKit([RUN])
    clock = {"now": NOW}
    sync = health_sync.HealthSync(source, _factory(), now=lambda: clock["now"], runner=lambda job: job())
    assert sync.start() is True

    clock["now"] = NOW + timedelta(seconds=30)
    assert sync.start() is False  # opening the app twice in a row reads once
    assert sync.start(force=True) is True  # pull-to-refresh, or Apple Health waking the app

    clock["now"] = NOW + timedelta(minutes=5)
    assert sync.start() is True


def test_only_one_sync_runs_at_a_time():
    held = []
    sync = health_sync.HealthSync(FakeHealthKit([RUN]), _factory(), now=lambda: NOW, runner=held.append)

    assert sync.start(force=True) is True
    assert sync.status()["running"] is True
    assert sync.start(force=True) is False

    held[0]()
    assert sync.status()["running"] is False


# Years of history (found on TestFlight: the first sync read everything at once
# and the app closed partway, then started over on every opening) -----------------


def _years(count):
    """`count` runs, one every three days, oldest first."""
    first = datetime(2022, 1, 3, 7, 0)
    return [Workout("Run", first + timedelta(days=3 * n), 30.0, km=5.0) for n in range(count)]


class Crash(BaseException):
    """The app being closed by iOS mid-sync: nothing after it runs, no except clause catches it."""


def test_a_long_history_is_read_in_batches_each_one_saved_as_it_goes():
    source = FakeHealthKit(_years(2 * health_sync.BATCH + 10))
    sync, factory = _sync(source)

    result = sync.run()

    assert result == {"added": 2 * health_sync.BATCH + 10, "skipped": 0}
    assert source.anchors_asked == [None, *(str(n).encode() for n in (health_sync.BATCH, 2 * health_sync.BATCH, 2 * health_sync.BATCH + 10))]
    assert source.limits_asked == [health_sync.BATCH] * 4
    assert factory().query(HealthSyncState).one().anchor == str(2 * health_sync.BATCH + 10).encode()


def test_when_the_app_closes_mid_sync_the_finished_batches_are_kept():
    source = FakeHealthKit(_years(2 * health_sync.BATCH))
    source.crash_samples_for = {f"uuid-{health_sync.BATCH + 3}"}
    source.crash_with = Crash
    sync, factory = _sync(source)

    with pytest.raises(Crash):
        sync.run()

    assert factory().query(HealthSyncState).one().anchor == str(health_sync.BATCH).encode()
    assert len(_rows(factory)) == health_sync.BATCH + 3

    # The next opening of the app: a fresh process, the same database.
    source.crash_samples_for = set()
    again, _ = _sync(source, factory)
    assert again.run() == {"added": health_sync.BATCH - 3, "skipped": 3}
    assert len(_rows(factory)) == 2 * health_sync.BATCH


# No crash loop: a sync that never finished isn't started again by itself ----------


def _crashed_once():
    source = FakeHealthKit([RUN, LIFT])
    source.crash_samples_for = {"uuid-0"}
    source.crash_with = Crash
    sync, factory = _sync(source)
    with pytest.raises(Crash):
        sync.start(force=True)
    source.crash_samples_for = set()
    return source, factory


def test_after_a_sync_that_never_finished_opening_the_app_does_not_start_another():
    source, factory = _crashed_once()
    reopened, _ = _sync(source, factory)

    assert reopened.start() is False
    status = reopened.status()
    assert status["interrupted"] is True
    assert health_sync.status_label(status, NOW) == "Apple Health · last sync didn't finish"


def test_trying_again_by_hand_finishes_it_and_syncs_resume_by_themselves():
    source, factory = _crashed_once()
    reopened, _ = _sync(source, factory)

    assert reopened.start(force=True) is True

    assert reopened.status()["interrupted"] is False
    assert len(_rows(factory)) == 2
    assert reopened.start() is True


def test_a_sync_running_now_is_not_taken_for_an_unfinished_one():
    held = []
    sync = health_sync.HealthSync(FakeHealthKit([RUN]), _factory(), now=lambda: NOW, runner=held.append)
    sync.start(force=True)
    seen = {}
    original = sync.source.workouts_since

    def look(anchor, limit=None):
        seen.update(sync.status())
        return original(anchor, limit)

    sync.source.workouts_since = look
    held[0]()

    assert seen["running"] is True and seen["interrupted"] is False


# Routes saved after the workout (#81) ------------------------------------------------

AFTER_RUN = datetime(2026, 11, 8, 18, 0, tzinfo=timezone.utc)


def _route(source, uuid="uuid-0"):
    start = source.workouts_since(None)[0][0]["start"]
    return [(start + n * 60, 40.0 + n / 1000, -74.0, 10.0 + n) for n in range(10)]


def test_a_route_saved_after_the_workout_arrives_with_the_next_sync():
    source = FakeHealthKit([RUN])
    sync, factory = _sync(source, now=AFTER_RUN)
    sync.run()
    before = _rows(factory)[0]
    assert not any(before["stream"]["lat"])

    source.routes["uuid-0"] = _route(source)
    result = sync.run()

    after = _rows(factory)[0]
    assert result == {"added": 0, "skipped": 0}
    assert [v for v in after["stream"]["lat"] if v is not None] == [p[1] for p in source.routes["uuid-0"]]
    assert factory().query(Activity).one().elevation_gain_meters == 9.0
    assert {k: v for k, v in after.items() if k != "stream"} == {k: v for k, v in before.items() if k != "stream"}


def test_a_late_route_reads_the_same_as_one_that_was_on_time():
    late = FakeHealthKit([RUN])
    sync, factory = _sync(late, now=AFTER_RUN)
    sync.run()
    late.routes["uuid-0"] = _route(late)
    sync.run()

    on_time = FakeHealthKit([RUN])
    on_time.routes["uuid-0"] = _route(on_time)
    other, other_factory = _sync(on_time, now=AFTER_RUN)
    other.run()

    assert _rows(factory) == _rows(other_factory)


def test_a_run_that_has_its_route_is_not_asked_about_again():
    source = FakeHealthKit([RUN])
    source.routes["uuid-0"] = _route(source)
    sync, _ = _sync(source, now=AFTER_RUN)

    sync.run()
    sync.run()

    assert source.routes_asked == []


def test_only_recent_runs_rides_and_walks_are_asked_about():
    # A lift never has a route, and an old run without one was indoors or untracked.
    old = Workout("Run", datetime(2026, 9, 1, 8, 0), 30.0, km=5.0)
    source = FakeHealthKit([old, RUN, LIFT])
    sync, _ = _sync(source, now=datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc))
    sync.run()
    assert source.routes_asked == []

    sync.run()

    assert source.routes_asked == ["uuid-1"]


def test_a_route_goes_to_its_own_workout_only():
    # Same hour, another start: not the workout the app has.
    source = FakeHealthKit([RUN])
    sync, factory = _sync(source, now=AFTER_RUN)
    sync.run()
    source.workouts = [Workout("Run", datetime(2026, 11, 8, 10, 50), 20.0, km=3.0)]
    source.routes["uuid-0"] = _route(source)

    sync._late_routes(factory(), newest_id=1)

    assert not any(_rows(factory)[0]["stream"]["lat"])
