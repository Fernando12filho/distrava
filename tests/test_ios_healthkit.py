"""The iPhone's Apple Health bridge (M5 #53).

HealthKit only exists on a phone, so these tests drive the bridge through a
stand-in for the thin HealthKit adapter. The real adapter is checked on the
iOS simulator."""

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mobile"))

from distrava import healthkit  # noqa: E402
from distrava.config import phone_config  # noqa: E402

START = datetime(2026, 11, 8, 15, 45, tzinfo=timezone.utc).timestamp()


class FakeAdapter:
    def __init__(self, available=True, request_status=healthkit.SHOULD_REQUEST):
        self.available = available
        self.request_status_value = request_status
        self.asked = 0
        self.anchors = []
        self.workouts = [
            {
                "uuid": "A1", "activity_code": 37, "start": START + 0.4, "end": START + 2910.4,
                "duration_seconds": 2910.0, "distance_meters": 8030.0, "avg_hr": 151.0, "max_hr": 171.0,
                "source_name": "Runner’s Apple Watch", "utc_offset_minutes": -300,
            }
        ]

    def is_available(self):
        return self.available

    def request_status(self):
        return self.request_status_value

    def earliest_shared(self):
        return START

    def request_authorization(self):
        self.asked += 1
        self.request_status_value = healthkit.UNNECESSARY

    def anchored_workouts(self, anchor, limit):
        self.anchors.append((anchor, limit))
        return self.workouts, b"next-anchor"

    def quantity_samples(self, kind, start, end):
        return {
            "hr": [(START + 1, 150.0), (START + 61, 152.0)],
            "distance_walking_running": [(START + 1, 10.0, "Runner’s Apple Watch")],
            "distance_cycling": [],
        }[kind]

    def route(self, uuid):
        return [(START + 1, 40.1, -74.2, 12.0), (START + 2, 40.1001, -74.2001, None)]

    def workouts_between(self, start, end):
        return [w for w in self.workouts if w["start"] < end and w["end"] > start]

    def resting_samples(self, since):
        return [(datetime(2026, 12, 1, 7, 0).timestamp(), 54.0)]


def test_phone_config_hands_the_app_apple_health(tmp_path):
    config = phone_config(tmp_path / "fitness.db", env={})

    assert isinstance(config["HEALTH_SOURCE"], healthkit.IOSHealthKit)


def test_phone_config_says_which_version_was_built(tmp_path):
    record = tmp_path / "_build.json"
    record.write_text('{"branch": "dev", "commit": "2b8e6c0", "build": "202612042101"}')

    config = phone_config(tmp_path / "fitness.db", env={}, build_info=record)

    assert config["BUILD_VERSION"] == {"label": "dev · 2b8e6c0 · Dec 4", "build": "202612042101"}


def test_a_build_from_no_branch_shows_the_commit(tmp_path):
    record = tmp_path / "_build.json"
    record.write_text('{"branch": null, "commit": "2b8e6c0", "build": "202612042101"}')

    assert phone_config(tmp_path / "fitness.db", env={}, build_info=record)["BUILD_VERSION"]["label"] == "2b8e6c0 · Dec 4"


@pytest.mark.parametrize("content", [None, "not json", "{}"])
def test_without_a_readable_record_the_app_still_starts(tmp_path, content):
    record = tmp_path / "_build.json"
    if content is not None:
        record.write_text(content)

    assert phone_config(tmp_path / "fitness.db", env={}, build_info=record)["BUILD_VERSION"] is None


def test_before_you_answer_the_question_it_needs_asking():
    assert healthkit.IOSHealthKit(FakeAdapter()).needs_authorization() is True


def test_once_answered_it_never_asks_again():
    adapter = FakeAdapter()
    kit = healthkit.IOSHealthKit(adapter)

    kit.request_authorization()

    assert adapter.asked == 1
    assert kit.needs_authorization() is False


def test_without_health_data_on_the_device_there_is_nothing_to_connect():
    # iPads without Health, some managed devices: never ask, never read.
    adapter = FakeAdapter(available=False)
    kit = healthkit.IOSHealthKit(adapter)

    kit.request_authorization()

    assert adapter.asked == 0
    assert kit.needs_authorization() is True


def test_a_workouts_route_can_be_asked_for_on_its_own():
    kit = healthkit.IOSHealthKit(FakeAdapter())

    [summary] = kit.workouts_between(START, START + 2910)

    assert kit.workout_route(summary) == [(START + 1, 40.1, -74.2, 12.0), (START + 2, 40.1001, -74.2001, None)]


def test_workouts_come_with_the_next_anchor():
    adapter = FakeAdapter()

    summaries, anchor = healthkit.IOSHealthKit(adapter).workouts_since(b"prev", 25)

    assert adapter.anchors == [(b"prev", 25)]
    assert anchor == b"next-anchor"
    assert summaries[0]["uuid"] == "A1" and summaries[0]["utc_offset_minutes"] == -300


def test_samples_join_both_distance_kinds_and_the_route():
    kit = healthkit.IOSHealthKit(FakeAdapter())
    summary, = kit.workouts_since(None, 25)[0]

    samples = kit.workout_samples(summary)

    assert samples["hr"] == [(START + 1, 150.0), (START + 61, 152.0)]
    assert samples["distance"] == [(START + 1, 10.0, "Runner’s Apple Watch")]
    assert samples["route"][1] == (START + 2, 40.1001, -74.2001, None)


def test_resting_heart_rate_is_dated_on_the_phone():
    readings = healthkit.IOSHealthKit(FakeAdapter()).resting_heart_rates(7)

    assert readings == [(datetime(2026, 12, 1).date(), 54.0)]


def test_a_healthkit_error_reaches_the_sync_as_an_error():
    adapter = FakeAdapter()

    def broken(anchor, limit):
        raise healthkit.HealthKitError("Authorization not determined")

    adapter.anchored_workouts = broken

    with pytest.raises(healthkit.HealthKitError, match="Authorization not determined"):
        healthkit.IOSHealthKit(adapter).workouts_since(None, 25)


def test_the_bridge_says_since_when_history_is_shared():
    assert healthkit.IOSHealthKit(FakeAdapter()).history_limit() == START
