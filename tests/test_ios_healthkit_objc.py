"""The iPhone's Apple Health bridge against real Apple objects (M5 #53).

HealthKit's queries only answer on a phone, but its objects (workouts, samples,
anchors) and CoreLocation's locations exist on a Mac too. These tests build
them and pass them through the same rubicon-objc the phone app ships, so the
way each value is read is checked here, not first on TestFlight. The first
TestFlight build failed every sync on exactly this: rubicon hands some
Foundation values (NSArray.count, NSDate.timeIntervalSince1970,
NSTimeZone.localTimeZone) back as methods, and a location's coordinate with
unnamed fields.

Runs on macOS with rubicon-objc installed (requirements-dev.txt); skipped elsewhere.
"""

import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

if sys.platform != "darwin":
    pytest.skip("Apple's frameworks only exist on macOS", allow_module_level=True)
objc = pytest.importorskip("rubicon.objc")
from rubicon.objc.runtime import load_library  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mobile"))

from distrava.healthkit import HealthKitError, RubiconHealthKit  # noqa: E402

ObjCClass = objc.ObjCClass
HK = load_library("HealthKit")
load_library("CoreLocation")

# 2026-11-08 15:45 UTC: 10:45 in New York, on standard time.
START = datetime(2026, 11, 8, 15, 45, tzinfo=timezone.utc).timestamp()


@pytest.fixture(scope="module")
def kit():
    return RubiconHealthKit()


def _date(seconds):
    return ObjCClass("NSDate").dateWithTimeIntervalSince1970_(seconds)


def _workout(zone=None):
    metres = ObjCClass("HKUnit").meterUnit()
    distance = ObjCClass("HKQuantity").quantityWithUnit_doubleValue_(metres, 8030.0)
    metadata = None
    if zone:
        key = objc.objc_const(HK, "HKMetadataKeyTimeZone")
        metadata = ObjCClass("NSDictionary").dictionaryWithObject_forKey_(ObjCClass("NSString").stringWithString_(zone), key)
    return ObjCClass("HKWorkout").workoutWithActivityType_startDate_endDate_duration_totalEnergyBurned_totalDistance_metadata_(
        37, _date(START), _date(START + 2910), 2910.0, None, distance, metadata
    )


def _array(*items):
    array = ObjCClass("NSMutableArray").array()
    for item in items:
        array.addObject_(item)
    return array


# Workouts ------------------------------------------------------------------------


def test_a_workout_reads_into_plain_values(kit):
    w = _workout(zone="America/New_York")

    summary = kit._summary(w)

    assert summary["uuid"] == str(w.UUID.UUIDString)
    assert summary["activity_code"] == 37
    assert summary["start"] == START and summary["end"] == START + 2910
    assert summary["duration_seconds"] == 2910.0
    assert summary["distance_meters"] == 8030.0
    assert summary["avg_hr"] is None and summary["max_hr"] is None
    assert summary["utc_offset_minutes"] == -300


def test_a_workout_without_a_zone_takes_the_phones(kit):
    summary = kit._summary(_workout())

    local = datetime.fromtimestamp(START).astimezone().utcoffset().total_seconds() // 60
    assert summary["utc_offset_minutes"] == local


def test_an_anchored_answer_gives_every_workout_and_an_anchor_to_keep(kit):
    anchor = ObjCClass("HKQueryAnchor").anchorFromValue_(42)

    summaries, kept = kit._anchored_result(_array(_workout(), _workout()).ptr, anchor.ptr)

    assert len(summaries) == 2 and summaries[0]["activity_code"] == 37
    assert isinstance(kept, bytes) and kept
    assert kit._unarchive_anchor(kept).isEqual_(anchor)


def test_an_anchored_answer_with_nothing_new(kit):
    anchor = ObjCClass("HKQueryAnchor").anchorFromValue_(42)

    summaries, _ = kit._anchored_result(_array().ptr, anchor.ptr)

    assert summaries == []


# Samples -------------------------------------------------------------------------


def _quantity_sample(identifier, unit, value, at):
    kind = ObjCClass("HKQuantityType").quantityTypeForIdentifier_(objc.objc_const(HK, identifier))
    quantity = ObjCClass("HKQuantity").quantityWithUnit_doubleValue_(unit, value)
    return ObjCClass("HKQuantitySample").quantitySampleWithType_quantity_startDate_endDate_(kind, quantity, _date(at), _date(at + 5))


def test_heart_rate_samples_read_as_time_and_bpm(kit):
    unit = ObjCClass("HKUnit")
    bpm = unit.countUnit().unitDividedByUnit_(unit.minuteUnit())
    samples = _array(
        _quantity_sample("HKQuantityTypeIdentifierHeartRate", bpm, 150.0, START + 1),
        _quantity_sample("HKQuantityTypeIdentifierHeartRate", bpm, 152.0, START + 61),
    )

    assert kit._sample_results(samples.ptr, lambda s: kit._quantity(s, "hr")) == [(START + 1, 150.0), (START + 61, 152.0)]


def test_distance_samples_read_as_time_metres_and_source(kit):
    sample = _quantity_sample("HKQuantityTypeIdentifierDistanceWalkingRunning", ObjCClass("HKUnit").meterUnit(), 10.0, START + 1)

    at, metres, source = kit._quantity(sample, "distance_walking_running")

    # A sample made on a Mac has no source; on the phone it names the watch or the phone.
    assert (at, metres, source) == (START + 1, 10.0, "")


def test_no_samples_is_an_empty_list(kit):
    assert kit._sample_results(None, lambda s: s) == []


# Route ---------------------------------------------------------------------------


def _location(lat, lon, at, altitude=None):
    if altitude is None:
        plain = ObjCClass("CLLocation").alloc().initWithLatitude_longitude_(lat, lon)
        coordinate = plain.coordinate
        return ObjCClass("CLLocation").alloc().initWithCoordinate_altitude_horizontalAccuracy_verticalAccuracy_timestamp_(
            coordinate, 0.0, 5.0, -1.0, _date(at)
        )
    coordinate = type(ObjCClass("CLLocation").alloc().initWithLatitude_longitude_(0.0, 0.0).coordinate)(lat, lon)
    return ObjCClass("CLLocation").alloc().initWithCoordinate_altitude_horizontalAccuracy_verticalAccuracy_timestamp_(
        coordinate, altitude, 5.0, 3.0, _date(at)
    )


def test_route_points_read_as_time_position_and_altitude(kit):
    batch = _array(_location(40.1, -74.2, START + 1, altitude=12.0), _location(40.1001, -74.2001, START + 2))

    points = kit._route_batch(batch.ptr)

    assert points == [(START + 1, 40.1, -74.2, 12.0), (START + 2, 40.1001, -74.2001, None)]


# Completion handlers -----------------------------------------------------------------


def test_healthkit_answers_through_a_real_completion_handler(kit):
    # A Mac has no Health data, so HealthKit answers with an error; on a phone,
    # with a status. Either way the answer arrives instead of a two-minute wait.
    try:
        assert kit.request_status() in (0, 1, 2)
    except HealthKitError as error:
        assert "unavailable" in str(error)


def test_a_failure_inside_a_completion_handler_fails_the_sync_at_once(kit):
    def start(finish, fail, guarded):
        threading.Thread(target=guarded(lambda: 1 / 0)).start()

    started = time.monotonic()
    with pytest.raises(HealthKitError, match="ZeroDivisionError"):
        kit._wait(start)
    assert time.monotonic() - started < 5


# Waking in the background ------------------------------------------------------------


class _Store:
    """Keeps what it was asked instead of running it; a Mac has no Health data."""

    def executeQuery_(self, query):
        self.query = query

    def enableBackgroundDeliveryForType_frequency_withCompletion_(self, kind, frequency, reply):
        self.background = (kind, frequency)


def _wake(kit, monkeypatch, changed, error=None):
    """Watches with a real observer query, then answers it the way HealthKit does."""
    replies = []
    make = kit._block
    monkeypatch.setattr(kit, "_block", lambda f, *types: (replies.append(f), make(f, *types))[1])
    monkeypatch.setattr(kit, "store", _Store())
    kit.watch_workouts(changed)

    told = []
    completion = objc.Block(lambda: told.append(True), None)
    replies[0](None, completion.block, error)
    return told


def test_ios_is_told_through_its_own_completion_handler(kit, monkeypatch):
    waiting = []

    told = _wake(kit, monkeypatch, waiting.append)

    assert str(kit.store.query.objectType.identifier) == "HKWorkoutTypeIdentifier"
    assert kit.store.background[1] == 1  # as soon as a workout is saved
    assert told == []
    waiting[0]()
    waiting[0]()
    assert told == [True]


def test_ios_is_told_even_when_the_app_fails_to_start_a_sync(kit, monkeypatch):
    def changed(done):
        raise RuntimeError("no")

    assert _wake(kit, monkeypatch, changed) == [True]


# How far back (iOS 27) ---------------------------------------------------------------


def test_the_latest_start_among_the_types_counts(kit):
    dates = ObjCClass("NSMutableDictionary").dictionary()
    dates.setObject_forKey_(_date(START), kit.workout_type)
    dates.setObject_forKey_(_date(START + 60), kit.types["hr"])

    assert kit._latest_date(dates.ptr) == START + 60


def test_no_dates_means_everything_is_shared(kit):
    assert kit._latest_date(ObjCClass("NSMutableDictionary").dictionary().ptr) is None
    assert kit._latest_date(None) is None


def test_an_ios_without_the_question_shares_everything(kit):
    if kit.store.respondsToSelector_(objc.SEL("getEarliestAuthorizedSampleDateForTypes:completion:")):
        pytest.skip("this system has the question")
    assert kit.earliest_shared() is None
