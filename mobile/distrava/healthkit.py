"""Apple Health on the iPhone (M5 #53): the bridge app/health_sync.py reads from.

Read-only: Distrava asks to read workouts, heart rate, distance, routes and
resting heart rate, and never asks to write. HealthKit is reached through a
thin adapter that hands back plain values (seconds since 1970, metres, bpm);
what the app does with them is decided in plain Python, tested without a phone.
"""

import threading
from datetime import datetime

# HKAuthorizationRequestStatus: whether the permission sheet still has to be
# shown. Read access itself is private to the phone; HealthKit never says
# whether you allowed it, only whether you were asked.
SHOULD_REQUEST = 1
UNNECESSARY = 2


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

    def workouts_since(self, anchor):
        return self._hk.anchored_workouts(anchor)

    def workout_samples(self, summary):
        start, end = summary["start"], summary["end"]
        return {
            "hr": self._hk.quantity_samples("hr", start, end),
            "distance": [
                *self._hk.quantity_samples("distance_walking_running", start, end),
                *self._hk.quantity_samples("distance_cycling", start, end),
            ],
            "route": self._hk.route(summary["uuid"]),
        }

    def resting_heart_rates(self, days):
        since = datetime.now().timestamp() - days * 86400
        # The watch measures resting heart rate once a day; the day is the
        # phone's own, as an export dates it.
        return [(datetime.fromtimestamp(t).date(), bpm) for t, bpm in self._hk.resting_samples(since)]


class RubiconHealthKit:
    """HKHealthStore through rubicon-objc. Every call waits for HealthKit's
    completion handler, so the sync thread reads it like ordinary code.

    Only runs inside the phone app; checked on the iOS simulator.
    """

    TIMEOUT = 120

    def __init__(self):
        from ctypes import c_bool, c_long, string_at

        from rubicon.objc import Block, ObjCClass, ObjCInstance, objc_const
        from rubicon.objc.runtime import load_library, objc_id

        lib = load_library("HealthKit")
        self._c = lambda name: objc_const(lib, name)
        self._cls = ObjCClass
        self._wrap = lambda ptr: ObjCInstance(ptr) if ptr else None
        self._block = Block
        self._id = objc_id
        self._bool = c_bool
        self._long = c_long
        self._string_at = string_at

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

    # Waiting on HealthKit --------------------------------------------------
    def _wait(self, start):
        """Runs `start(finish)`; HealthKit calls finish(value) or fail(message) later."""
        done = threading.Event()
        box = {}

        def finish(value=None):
            box["value"] = value
            done.set()

        def fail(error):
            box["error"] = str(self._wrap(error).localizedDescription) if error else "HealthKit failed"
            done.set()

        start(finish, fail)
        if not done.wait(self.TIMEOUT):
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
        def start(finish, fail):
            def handler(status, error):
                fail(error) if error else finish(int(status))

            self._handler = self._block(handler, None, self._long, self._id)
            self.store.getRequestStatusForAuthorizationToShareTypes_readTypes_completion_(
                None, self._read_types(), self._handler
            )

        return self._wait(start)

    def request_authorization(self):
        def start(finish, fail):
            def handler(success, error):
                fail(error) if error else finish(bool(success))

            self._handler = self._block(handler, None, self._bool, self._id)
            # Nothing to share: Distrava never writes to Apple Health.
            self.store.requestAuthorizationToShareTypes_readTypes_completion_(None, self._read_types(), self._handler)

        return self._wait(start)

    # Workouts --------------------------------------------------------------
    def anchored_workouts(self, anchor):
        anchor_object = None
        if anchor:
            data = self._cls("NSData").dataWithBytes_length_(anchor, len(anchor))
            anchor_object = self._cls("NSKeyedUnarchiver").unarchivedObjectOfClass_fromData_error_(
                self._cls("HKQueryAnchor"), data, None
            )

        def start(finish, fail):
            def handler(query, added, deleted, new_anchor, error):
                if error:
                    fail(error)
                    return
                # Read everything now: HealthKit's objects aren't kept past this call.
                added = self._wrap(added)
                summaries = [self._summary(added.objectAtIndex_(i)) for i in range(added.count)] if added else []
                archived = self._cls("NSKeyedArchiver").archivedDataWithRootObject_requiringSecureCoding_error_(
                    self._wrap(new_anchor), True, None
                )
                finish((summaries, self._string_at(archived.bytes, archived.length)))

            self._handler = self._block(handler, None, self._id, self._id, self._id, self._id, self._id)
            query = self._cls("HKAnchoredObjectQuery").alloc().initWithType_predicate_anchor_limit_resultsHandler_(
                self.workout_type, None, anchor_object, 0, self._handler
            )
            self.store.executeQuery_(query)

        return self._wait(start)

    def _summary(self, w):
        stats = w.statisticsForType_(self.types["hr"])
        average = stats.averageQuantity() if stats else None
        maximum = stats.maximumQuantity() if stats else None
        distance = w.totalDistance
        # The zone the workout happened in, as the watch recorded it; the phone's
        # own zone only when the watch didn't say.
        metadata = w.metadata
        zone_name = metadata.objectForKey_(self._c("HKMetadataKeyTimeZone")) if metadata else None
        zone = self._cls("NSTimeZone").timeZoneWithName_(zone_name) if zone_name else None
        zone = zone or self._cls("NSTimeZone").localTimeZone
        return {
            "uuid": str(w.UUID.UUIDString),
            "activity_code": int(w.workoutActivityType),
            "start": float(w.startDate.timeIntervalSince1970),
            "end": float(w.endDate.timeIntervalSince1970),
            "duration_seconds": float(w.duration),
            "distance_meters": float(distance.doubleValueForUnit_(self.metres)) if distance else None,
            "avg_hr": float(average.doubleValueForUnit_(self.bpm)) if average else None,
            "max_hr": float(maximum.doubleValueForUnit_(self.bpm)) if maximum else None,
            "source_name": str(w.sourceRevision.source.name),
            "utc_offset_minutes": int(zone.secondsFromGMTForDate_(w.startDate)) // 60,
        }

    # Samples ---------------------------------------------------------------
    def _samples(self, sample_type, predicate, convert):
        def start(finish, fail):
            def handler(query, results, error):
                if error:
                    fail(error)
                    return
                results = self._wrap(results)
                finish([convert(results.objectAtIndex_(i)) for i in range(results.count)] if results else [])

            self._handler = self._block(handler, None, self._id, self._id, self._id)
            sort = self._cls("NSSortDescriptor").sortDescriptorWithKey_ascending_(
                self._c("HKSampleSortIdentifierStartDate"), True
            )
            query = self._cls("HKSampleQuery").alloc().initWithSampleType_predicate_limit_sortDescriptors_resultsHandler_(
                sample_type, predicate, 0, self._cls("NSArray").arrayWithObject_(sort), self._handler
            )
            self.store.executeQuery_(query)

        return self._wait(start)

    def _between(self, start, end):
        date = self._cls("NSDate").dateWithTimeIntervalSince1970_
        return self._cls("HKQuery").predicateForSamplesWithStartDate_endDate_options_(date(start), date(end), 0)

    def quantity_samples(self, kind, start, end):
        unit = self.bpm if kind == "hr" else self.metres

        def convert(sample):
            at = float(sample.startDate.timeIntervalSince1970)
            value = float(sample.quantity.doubleValueForUnit_(unit))
            return (at, value) if kind == "hr" else (at, value, str(sample.sourceRevision.source.name))

        return self._samples(self.types[kind], self._between(start, end), convert)

    def resting_samples(self, since):
        def convert(sample):
            return float(sample.startDate.timeIntervalSince1970), float(sample.quantity.doubleValueForUnit_(self.bpm))

        now = self._cls("NSDate").date().timeIntervalSince1970
        return self._samples(self.types["resting"], self._between(since, now), convert)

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

    def _route_points(self, route):
        def start(finish, fail):
            batch = []

            def handler(query, locations, done, error):
                if error:
                    fail(error)
                    return
                locations = self._wrap(locations)
                for i in range(locations.count if locations else 0):
                    loc = locations.objectAtIndex_(i)
                    coordinate = loc.coordinate
                    # A negative vertical accuracy means the altitude wasn't measured.
                    altitude = float(loc.altitude) if loc.verticalAccuracy >= 0 else None
                    batch.append((float(loc.timestamp.timeIntervalSince1970), coordinate.latitude, coordinate.longitude, altitude))
                if done:
                    finish(batch)

            self._handler = self._block(handler, None, self._id, self._id, self._bool, self._id)
            query = self._cls("HKWorkoutRouteQuery").alloc().initWithRoute_dataHandler_(route, self._handler)
            self.store.executeQuery_(query)

        return self._wait(start)
