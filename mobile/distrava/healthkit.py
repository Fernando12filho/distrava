"""Apple Health on the iPhone (M5 #53): the bridge app/health_sync.py reads from.

Read-only: Distrava asks to read workouts, heart rate, distance, routes and
resting heart rate, and never asks to write. HealthKit is reached through a
thin adapter that hands back plain values (seconds since 1970, metres, bpm);
what the app does with them is decided in plain Python, tested without a phone.
"""

import sys
import threading
from datetime import datetime

# HKAuthorizationRequestStatus: whether the permission sheet still has to be
# shown. Read access itself is private to the phone; HealthKit never says
# whether you allowed it, only whether you were asked.
SHOULD_REQUEST = 1
UNNECESSARY = 2

# HKUpdateFrequencyImmediate: wake the app as soon as a workout is saved.
IMMEDIATE = 1


class HealthKitError(RuntimeError):
    pass


class IOSHealthKit:
    def __init__(self, adapter=None):
        # Built on first use: the real adapter only loads on a phone.
        self._adapter = adapter

    @property
    def _hk(self):
        if self._adapter is None:
            self._adapter = RubiconHealthKit()
        return self._adapter

    def needs_authorization(self):
        if not self._hk.is_available():
            return True
        return self._hk.request_status() != UNNECESSARY

    def request_authorization(self):
        if self._hk.is_available():
            self._hk.request_authorization()

    def watch_workouts(self, changed):
        if self._hk.is_available():
            self._hk.watch_workouts(changed)

    def history_limit(self):
        """Since when Apple Health shares data with the app; None when it shares everything."""
        return self._hk.earliest_shared()

    def workouts_since(self, anchor, limit):
        return self._hk.anchored_workouts(anchor, limit)

    def workout_samples(self, summary):
        start, end = summary["start"], summary["end"]
        return {
            "hr": self._hk.quantity_samples("hr", start, end),
            "distance": [
                *self._hk.quantity_samples("distance_walking_running", start, end),
                *self._hk.quantity_samples("distance_cycling", start, end),
            ],
            "route": self.workout_route(summary),
        }

    def workouts_between(self, start, end):
        return self._hk.workouts_between(start, end)

    def workout_route(self, summary):
        return self._hk.route(summary["uuid"])

    def resting_heart_rates(self, days):
        since = datetime.now().timestamp() - days * 86400
        # The watch measures resting heart rate once a day; the day is the
        # phone's own, as an export dates it.
        return [(datetime.fromtimestamp(t).date(), bpm) for t, bpm in self._hk.resting_samples(since)]


class RubiconHealthKit:
    """HKHealthStore through rubicon-objc. Every call waits for HealthKit's
    completion handler, so the sync thread reads it like ordinary code.

    Only runs inside the phone app. How each value is read is checked on a Mac
    against real HealthKit and CoreLocation objects
    (tests/test_ios_healthkit_objc.py); the queries themselves only on a phone.
    """

    TIMEOUT = 120
    # Asking whether you connected Apple Health reads no data, so it answers fast or not at all.
    STATUS_TIMEOUT = 30

    # Replies still owed when we stopped waiting. HealthKit may yet call them,
    # and calling one Python already freed would close the app.
    _unanswered = ()

    def __init__(self):
        from ctypes import CDLL, c_bool, c_long, c_void_p, string_at

        from rubicon.objc import SEL, Block, ObjCClass, ObjCInstance, objc_const
        from rubicon.objc.api import ObjCBlock, ObjCBoundMethod
        from rubicon.objc.runtime import load_library, objc_id

        lib = load_library("HealthKit")
        self._c = lambda name: objc_const(lib, name)
        self._cls = ObjCClass
        self._wrap = lambda ptr: ObjCInstance(ptr) if ptr else None
        self._bound_method = ObjCBoundMethod
        self._block = Block
        self._selector = SEL
        self._id = objc_id
        self._bool = c_bool
        self._long = c_long
        self._string_at = string_at
        self._objc_block = ObjCBlock
        system = CDLL(None)
        self._block_copy, self._block_release = system._Block_copy, system._Block_release
        self._block_copy.restype, self._block_copy.argtypes = c_void_p, [c_void_p]
        self._block_release.restype, self._block_release.argtypes = None, [c_void_p]

        self.store = ObjCClass("HKHealthStore").alloc().init()
        quantity = ObjCClass("HKQuantityType").quantityTypeForIdentifier_
        self.types = {
            "hr": quantity(self._c("HKQuantityTypeIdentifierHeartRate")),
            "distance_walking_running": quantity(self._c("HKQuantityTypeIdentifierDistanceWalkingRunning")),
            "distance_cycling": quantity(self._c("HKQuantityTypeIdentifierDistanceCycling")),
            "resting": quantity(self._c("HKQuantityTypeIdentifierRestingHeartRate")),
        }
        self.workout_type = ObjCClass("HKObjectType").workoutType()
        self.route_type = ObjCClass("HKSeriesType").workoutRouteType()
        unit = ObjCClass("HKUnit")
        self.bpm = unit.countUnit().unitDividedByUnit_(unit.minuteUnit())
        self.metres = unit.meterUnit()

    # Reading values --------------------------------------------------------
    def _get(self, obj, name):
        """A property's value. rubicon reads the ones the runtime lists as
        properties; others (NSDate.timeIntervalSince1970, class properties
        such as NSTimeZone.localTimeZone) come back as methods to call."""
        value = getattr(obj, name)
        return value() if isinstance(value, self._bound_method) else value

    def _seconds(self, date):
        return float(self._get(date, "timeIntervalSince1970"))

    def _items(self, ptr):
        """An NSArray handed to a completion handler, as a list."""
        array = self._wrap(ptr)
        return list(array) if array is not None else []

    @staticmethod
    def _lat_lon(coordinate):
        # rubicon builds CLLocationCoordinate2D from its type encoding, which
        # names no fields: latitude, then longitude, in that order.
        return tuple(getattr(coordinate, name) for name, _ in coordinate._fields_)

    def _source_name(self, sample):
        revision = self._get(sample, "sourceRevision")
        if revision is None:
            return ""
        return str(self._get(self._get(revision, "source"), "name"))

    # Waiting on HealthKit --------------------------------------------------
    def _wait(self, start, timeout=None):
        """Runs `start(finish, fail, guarded)`; HealthKit calls finish(value) or fail(message) later.

        `start` returns the reply it handed over. It is held here, per question:
        a sync and a page can ask at the same moment."""
        done = threading.Event()
        box = {}

        def finish(value=None):
            box["value"] = value
            done.set()

        def fail(error):
            box["error"] = str(self._wrap(error).localizedDescription) if error else "HealthKit failed"
            done.set()

        def guarded(handler):
            # An exception inside a completion handler would be lost on
            # HealthKit's thread and leave the sync waiting; it fails it instead.
            def run(*args):
                try:
                    handler(*args)
                except Exception as error:  # noqa: BLE001
                    box["error"] = f"{type(error).__name__}: {error}"
                    done.set()

            return run

        reply = start(finish, fail, guarded)
        if not done.wait(min(timeout or self.TIMEOUT, self.TIMEOUT)):
            self._unanswered = (*self._unanswered, reply)
            raise HealthKitError("Apple Health didn't answer in time")
        if "error" in box:
            raise HealthKitError(box["error"])
        return box.get("value")

    def _read_types(self):
        types = self._cls("NSMutableSet").set()
        for t in (self.workout_type, self.route_type, *self.types.values()):
            types.addObject_(t)
        return types

    # Authorization ---------------------------------------------------------
    def is_available(self):
        return bool(self._cls("HKHealthStore").isHealthDataAvailable())

    def request_status(self):
        def start(finish, fail, guarded):
            def handler(status, error):
                fail(error) if error else finish(int(status))

            reply = self._block(guarded(handler), None, self._long, self._id)
            self.store.getRequestStatusForAuthorizationToShareTypes_readTypes_completion_(
                None, self._read_types(), reply
            )
            return reply

        return self._wait(start, self.STATUS_TIMEOUT)

    def request_authorization(self):
        def start(finish, fail, guarded):
            def handler(success, error):
                fail(error) if error else finish(bool(success))

            reply = self._block(guarded(handler), None, self._bool, self._id)
            # Nothing to share: Distrava never writes to Apple Health.
            self.store.requestAuthorizationToShareTypes_readTypes_completion_(None, self._read_types(), reply)
            return reply

        return self._wait(start)

    def _latest_date(self, dates):
        """The latest start among the types you limited: before it, a workout may be
        missing or come without its heart rate. Types shared in full aren't listed."""
        dates = self._wrap(dates)
        if dates is None:
            return None
        return max((self._seconds(d) for d in self._get(dates, "allValues")), default=None)

    def earliest_shared(self):
        # iOS 27 lets you share only the past 30 days. Asked by name, since older
        # systems, and the SDK this is built with, don't have the question.
        if not self.store.respondsToSelector_(self._selector("getEarliestAuthorizedSampleDateForTypes:completion:")):
            return None

        def start(finish, fail, guarded):
            def handler(dates, error):
                fail(error) if error else finish(self._latest_date(dates))

            reply = self._block(guarded(handler), None, self._id, self._id)
            self.store.getEarliestAuthorizedSampleDateForTypes_completion_(self._read_types(), reply)
            return reply

        return self._wait(start, self.STATUS_TIMEOUT)

    # Waking in the background ------------------------------------------------
    def _once(self, completion):
        """HealthKit's completion handler as a function that calls it one time.

        Copied, because the handler is only ours until the callback returns and
        the sync answers later."""
        kept = self._block_copy(completion)
        lock = threading.Lock()
        waiting = [kept]

        def done():
            with lock:
                if not waiting:
                    return
                block = waiting.pop()
            self._objc_block(self._id(block), None)()
            self._block_release(block)

        return done

    def watch_workouts(self, changed):
        """Calls `changed(done)` when a workout is saved, waking the app if it's in
        the background. `done` must be called every time: after three wakes
        without it, iOS stops waking the app."""

        def woken(query, completion, error):
            done = self._once(completion)
            if error:
                print(f"Apple Health observer: {self._wrap(error).localizedDescription}", file=sys.stderr)
                done()
                return
            try:
                changed(done)
            except Exception as problem:  # noqa: BLE001 — iOS is told whatever happens here
                print(f"Apple Health wake failed: {problem!r}", file=sys.stderr)
                done()

        def enabled(success, error):
            if error:
                print(f"Background delivery: {self._wrap(error).localizedDescription}", file=sys.stderr)

        # Both stay for as long as the app runs.
        self._watching = (
            self._block(woken, None, self._id, self._id, self._id),
            self._block(enabled, None, self._bool, self._id),
        )
        query = self._cls("HKObserverQuery").alloc().initWithSampleType_predicate_updateHandler_(
            self.workout_type, None, self._watching[0]
        )
        self.store.executeQuery_(query)
        self.store.enableBackgroundDeliveryForType_frequency_withCompletion_(self.workout_type, IMMEDIATE, self._watching[1])

    # Workouts --------------------------------------------------------------
    def _archive_anchor(self, anchor):
        data = self._cls("NSKeyedArchiver").archivedDataWithRootObject_requiringSecureCoding_error_(anchor, True, None)
        return self._string_at(self._get(data, "bytes"), self._get(data, "length"))

    def _unarchive_anchor(self, raw):
        data = self._cls("NSData").dataWithBytes_length_(raw, len(raw))
        return self._cls("NSKeyedUnarchiver").unarchivedObjectOfClass_fromData_error_(
            self._cls("HKQueryAnchor"), data, None
        )

    def _anchored_result(self, added, new_anchor):
        # Read everything now: HealthKit's objects aren't kept past the handler.
        return [self._summary(w) for w in self._items(added)], self._archive_anchor(self._wrap(new_anchor))

    def anchored_workouts(self, anchor, limit):
        anchor_object = self._unarchive_anchor(anchor) if anchor else None

        def start(finish, fail, guarded):
            def handler(query, added, deleted, new_anchor, error):
                if error:
                    fail(error)
                    return
                finish(self._anchored_result(added, new_anchor))

            reply = self._block(guarded(handler), None, self._id, self._id, self._id, self._id, self._id)
            query = self._cls("HKAnchoredObjectQuery").alloc().initWithType_predicate_anchor_limit_resultsHandler_(
                self.workout_type, None, anchor_object, limit, reply
            )
            self.store.executeQuery_(query)
            return reply

        return self._wait(start)

    def workouts_between(self, start, end):
        return self._samples(self.workout_type, self._between(start, end), self._summary)

    def _summary(self, w):
        stats = w.statisticsForType_(self.types["hr"])
        average = self._get(stats, "averageQuantity") if stats else None
        maximum = self._get(stats, "maximumQuantity") if stats else None
        distance = self._get(w, "totalDistance")
        start = self._get(w, "startDate")
        # The zone the workout happened in, as the watch recorded it; the phone's
        # own zone only when the watch didn't say.
        metadata = self._get(w, "metadata")
        zone_name = metadata.objectForKey_(self._c("HKMetadataKeyTimeZone")) if metadata else None
        zone = self._cls("NSTimeZone").timeZoneWithName_(zone_name) if zone_name else None
        zone = zone or self._get(self._cls("NSTimeZone"), "localTimeZone")
        return {
            "uuid": str(self._get(self._get(w, "UUID"), "UUIDString")),
            "activity_code": int(self._get(w, "workoutActivityType")),
            "start": self._seconds(start),
            "end": self._seconds(self._get(w, "endDate")),
            "duration_seconds": float(self._get(w, "duration")),
            "distance_meters": float(distance.doubleValueForUnit_(self.metres)) if distance else None,
            "avg_hr": float(average.doubleValueForUnit_(self.bpm)) if average else None,
            "max_hr": float(maximum.doubleValueForUnit_(self.bpm)) if maximum else None,
            "source_name": self._source_name(w),
            "utc_offset_minutes": int(zone.secondsFromGMTForDate_(start)) // 60,
        }

    # Samples ---------------------------------------------------------------
    def _sample_results(self, results, convert):
        return [convert(sample) for sample in self._items(results)]

    def _samples(self, sample_type, predicate, convert):
        def start(finish, fail, guarded):
            def handler(query, results, error):
                if error:
                    fail(error)
                    return
                finish(self._sample_results(results, convert))

            reply = self._block(guarded(handler), None, self._id, self._id, self._id)
            sort = self._cls("NSSortDescriptor").sortDescriptorWithKey_ascending_(
                self._c("HKSampleSortIdentifierStartDate"), True
            )
            query = self._cls("HKSampleQuery").alloc().initWithSampleType_predicate_limit_sortDescriptors_resultsHandler_(
                sample_type, predicate, 0, self._cls("NSArray").arrayWithObject_(sort), reply
            )
            self.store.executeQuery_(query)
            return reply

        return self._wait(start)

    def _between(self, start, end):
        date = self._cls("NSDate").dateWithTimeIntervalSince1970_
        return self._cls("HKQuery").predicateForSamplesWithStartDate_endDate_options_(date(start), date(end), 0)

    def _quantity(self, sample, kind):
        at = self._seconds(self._get(sample, "startDate"))
        value = float(self._get(sample, "quantity").doubleValueForUnit_(self.bpm if kind in ("hr", "resting") else self.metres))
        return (at, value) if kind in ("hr", "resting") else (at, value, self._source_name(sample))

    def quantity_samples(self, kind, start, end):
        return self._samples(self.types[kind], self._between(start, end), lambda s: self._quantity(s, kind))

    def resting_samples(self, since):
        now = self._seconds(self._cls("NSDate").date())
        return self._samples(self.types["resting"], self._between(since, now), lambda s: self._quantity(s, "resting"))

    def route(self, uuid):
        workouts = self._samples(
            self.workout_type,
            self._cls("HKQuery").predicateForObjectWithUUID_(self._cls("NSUUID").alloc().initWithUUIDString_(uuid)),
            lambda w: w,
        )
        if not workouts:
            return []
        routes = self._samples(self.route_type, self._cls("HKQuery").predicateForObjectsFromWorkout_(workouts[0]), lambda r: r)
        points = []
        for route in routes:
            points.extend(self._route_points(route))
        return points

    def _route_batch(self, locations):
        batch = []
        for loc in self._items(locations):
            lat, lon = self._lat_lon(self._get(loc, "coordinate"))
            # A negative vertical accuracy means the altitude wasn't measured.
            altitude = float(self._get(loc, "altitude")) if self._get(loc, "verticalAccuracy") >= 0 else None
            batch.append((self._seconds(self._get(loc, "timestamp")), lat, lon, altitude))
        return batch

    def _route_points(self, route):
        def start(finish, fail, guarded):
            batch = []

            def handler(query, locations, done, error):
                if error:
                    fail(error)
                    return
                batch.extend(self._route_batch(locations))
                if done:
                    finish(batch)

            reply = self._block(guarded(handler), None, self._id, self._id, self._bool, self._id)
            query = self._cls("HKWorkoutRouteQuery").alloc().initWithRoute_dataHandler_(route, reply)
            self.store.executeQuery_(query)
            return reply

        return self._wait(start)
