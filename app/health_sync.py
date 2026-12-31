"""Apple Health on the phone (M5 #53): new workouts arrive without an export.

`source` is the phone's HealthKit bridge (mobile/distrava/healthkit.py), or a
stand-in in tests. It hands over plain values: times as seconds since 1970
(UTC), distances in metres. Everything else happens here, through the same
code an export import uses, so a workout reads the same whichever way it came.

The bridge's side of the contract:
  needs_authorization() -> bool
  request_authorization()                      blocks until you answer
  history_limit() -> seconds | None             since when data is shared; None: everything
  workouts_since(anchor, limit) -> (summaries, next anchor)
  workout_samples(summary) -> {"hr": [(t, bpm)], "distance": [(t, m, device)],
                               "route": [(t, lat, lon, elevation | None)]}
  workouts_between(start, end) -> summaries
  workout_route(summary) -> [(t, lat, lon, elevation | None)]
  resting_heart_rates(days) -> [(date, bpm)]
  watch_workouts(changed)                      optional; calls changed(done) when a
                                               workout is saved, also in the background
"""

import math
import sys
import threading
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from app import analytics, parser, training_rules
from app.models import Activity, ActivityStream, HealthSyncState

# Opening the app twice in a row reads Apple Health once; a pull-to-refresh or
# Apple Health waking the app always reads.
AUTO_SYNC_SPACING = timedelta(minutes=5)

# iOS gives a woken app under half a minute and wants an answer within it. A
# sync still going keeps its finished batches and goes on at the next wake.
BACKGROUND_SECONDS = 20

# Workouts read from Apple Health at a time. Years of history read at once
# closed the app on the phone; a batch at a time keeps memory small, and each
# finished batch is kept even if the app is closed partway.
BATCH = 25

# A batch can come back empty while more workouts follow, when the phone leaves out
# ones you don't share. A few in a row with nothing means the end.
EMPTY_BATCHES = 5

# The watch can save a route after the workout itself (#81), so each sync looks
# again at recent workouts without one. Past a week it was indoors or untracked.
LATE_ROUTE_WINDOW = timedelta(days=7)
ROUTE_TYPES = ("Run", "Cycle", "Walk")

# HKWorkoutActivityType raw values, named as an export names them
# ("HKWorkoutActivityTypeRunning" → "Running" → "Run").
_HK_ACTIVITY_NAMES = {
    1: "AmericanFootball", 2: "Archery", 3: "AustralianFootball", 4: "Badminton", 5: "Baseball",
    6: "Basketball", 7: "Bowling", 8: "Boxing", 9: "Climbing", 10: "Cricket", 11: "CrossTraining",
    12: "Curling", 13: "Cycling", 14: "Dance", 15: "DanceInspiredTraining", 16: "Elliptical",
    17: "EquestrianSports", 18: "Fencing", 19: "Fishing", 20: "FunctionalStrengthTraining", 21: "Golf",
    22: "Gymnastics", 23: "Handball", 24: "Hiking", 25: "Hockey", 26: "Hunting", 27: "Lacrosse",
    28: "MartialArts", 29: "MindAndBody", 30: "MixedMetabolicCardioTraining", 31: "PaddleSports",
    32: "Play", 33: "PreparationAndRecovery", 34: "Racquetball", 35: "Rowing", 36: "Rugby",
    37: "Running", 38: "Sailing", 39: "SkatingSports", 40: "SnowSports", 41: "Soccer", 42: "Softball",
    43: "Squash", 44: "StairClimbing", 45: "SurfingSports", 46: "Swimming", 47: "TableTennis",
    48: "Tennis", 49: "TrackAndField", 50: "TraditionalStrengthTraining", 51: "Volleyball",
    52: "Walking", 53: "WaterFitness", 54: "WaterPolo", 55: "WaterSports", 56: "Wrestling", 57: "Yoga",
    58: "Barre", 59: "CoreTraining", 60: "CrossCountrySkiing", 61: "DownhillSkiing", 62: "Flexibility",
    63: "HighIntensityIntervalTraining", 64: "JumpRope", 65: "Kickboxing", 66: "Pilates",
    67: "Snowboarding", 68: "Stairs", 69: "StepTraining", 70: "WheelchairWalkPace",
    71: "WheelchairRunPace", 72: "TaiChi", 73: "MixedCardio", 74: "HandCycling", 75: "DiscSports",
    76: "FitnessGaming", 77: "CardioDance", 78: "SocialDance", 79: "Pickleball", 80: "Cooldown",
    82: "SwimBikeRun", 83: "Transition", 84: "UnderwaterDiving", 3000: "Other",
}


def activity_type(code):
    name = _HK_ACTIVITY_NAMES.get(code, "Other")
    return parser._normalize_activity_type(name)


# An export writes every time to the second; truncating the same way keeps a
# synced workout's dedup key equal to the one its export import would get.
def _second(epoch):
    return math.floor(epoch)


def _utc(epoch):
    return datetime.fromtimestamp(_second(epoch), timezone.utc).replace(tzinfo=None)


def _workout(summary):
    return {
        "activity_type": activity_type(summary["activity_code"]),
        "start_time": _utc(summary["start"]),
        "end_time": _utc(summary["end"]),
        "utc_offset_minutes": summary["utc_offset_minutes"],
        "duration_seconds": int(round(summary["duration_seconds"])),
        "distance_meters": summary["distance_meters"] or 0.0,
        "source_device": summary["source_name"],
        "summary_avg_hr": summary["avg_hr"],
        "summary_max_hr": summary["max_hr"],
    }


def _stream(summary, samples):
    start, end = _second(summary["start"]), _second(summary["end"])

    def elapsed(t):
        at = _second(t)
        return at - start if start <= at <= end else None

    hr = {}
    for t, bpm in samples.get("hr", []):
        if (e := elapsed(t)) is not None:
            hr[e] = float(bpm)
    distance_by_source = {}
    for t, meters, device in samples.get("distance", []):
        if (e := elapsed(t)) is not None:
            distance_by_source.setdefault(device or "", {})[e] = float(meters)
    route = [
        {"elapsed": e, "lat": lat, "lon": lon, "elevation": elevation}
        for t, lat, lon, elevation in samples.get("route", [])
        if (e := elapsed(t)) is not None
    ]
    return parser.build_stream(hr, distance_by_source, route)


def _has_route(stream_data):
    return any(v is not None for v in stream_data.get("lat") or [])


def _already_there(db, w):
    if db.query(Activity).filter_by(dedup_key=parser.make_dedup_key(
        w["activity_type"], w["start_time"], w["duration_seconds"]
    )).first():
        return True
    # The watch and the phone can both log one run, seconds apart: same type,
    # overlapping time is the same workout (as in an export import).
    return (
        db.query(Activity)
        .filter(
            Activity.activity_type == w["activity_type"],
            Activity.start_time < w["end_time"],
            Activity.end_time > w["start_time"],
        )
        .first()
        is not None
    )


def status_label(status, now):
    """The one line Today and More show about the sync (DS-25)."""
    if status["needs_authorization"]:
        return "Apple Health · not connected"
    if status["running"]:
        return "Apple Health · syncing…"
    if status["interrupted"]:
        return "Apple Health · last sync didn't finish"
    if status["last_error"]:
        return "Apple Health · couldn't sync, pull to try again"
    last = status["last_sync_at"]
    if last is None:
        return "Apple Health · not synced yet"
    minutes = int((now.astimezone(timezone.utc).replace(tzinfo=None) - last).total_seconds() // 60)
    if minutes < 1:
        return "Apple Health · synced just now"
    if minutes < 60:
        return f"Apple Health · synced {minutes} min ago"
    if minutes < 24 * 60:
        return f"Apple Health · synced {minutes // 60} h ago"
    return f"Apple Health · synced {last.strftime('%b')} {last.day}"


def _threaded(job):
    threading.Thread(target=job, daemon=True).start()


class HealthSync:
    def __init__(self, source, session_factory, now=None, runner=_threaded):
        self.source = source
        self.session_factory = session_factory
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.runner = runner
        self._lock = threading.Condition()
        self._running = False
        self._last_started = None
        # Permission, once given, is remembered: asking the phone again on every
        # page would make pages wait for Apple Health.
        self._connected = False
        self._in_background = lambda: False
        self._may_watch = self._watching = False

    # Starting --------------------------------------------------------------
    def start(self, force=False):
        """Runs a sync in the background. False if one is running or one ran moments ago."""
        # A sync the phone cut off isn't retried by itself: if it is what closes
        # the app, the app would close on every opening. A pull or Try again does.
        if not force and self._was_interrupted():
            return False
        # iOS may load the page while the app is woken in the background; that wake syncs already.
        if not force and self._in_background():
            return False
        with self._lock:
            now = self.now()
            if self._running:
                return False
            if not force and self._last_started is not None and now - self._last_started < AUTO_SYNC_SPACING:
                return False
            self._running = True
            # Only automatic syncs set the spacing: a pull reads on top of them
            # and never makes the next opening wait.
            if not force:
                self._last_started = now

        def job():
            try:
                self.run()
            finally:
                self._release()

        self.runner(job)
        return True

    def _release(self):
        with self._lock:
            self._running = False
            self._lock.notify_all()

    def connect(self):
        """Asks for read access to Apple Health, then syncs."""
        # A watch started without permission was dropped by iOS, so it starts again.
        if self.source.needs_authorization():
            self._watching = False
        try:
            self.source.request_authorization()
        except Exception as error:  # noqa: BLE001 — "Don't Allow" is an answer: the card simply stays
            print(f"Apple Health permission: {error!r}", file=sys.stderr)
            return False
        self._begin_watching()
        return self.start(force=True)

    # In the background (#54) -------------------------------------------------
    def watch(self, in_background):
        """Lets Apple Health wake the app for new workouts. Called as the app starts,
        since iOS delivers a wake right after launch. `in_background` says whether
        the app is off screen; on screen, the page syncs."""
        self._in_background = in_background
        self._may_watch = True
        db = self.session_factory()
        try:
            state = db.query(HealthSyncState).first()
            synced_before = bool(state and state.last_sync_at)
        finally:
            db.close()
        # Not asked of Apple Health: starting the app shouldn't wait for it.
        if synced_before:
            self._begin_watching()

    def _begin_watching(self):
        if self._may_watch and not self._watching and hasattr(self.source, "watch_workouts"):
            self._watching = True
            self.source.watch_workouts(self._woken)

    def _woken(self, done):
        told = threading.Lock()

        def tell():
            if told.acquire(blocking=False):
                done()

        limit = threading.Timer(BACKGROUND_SECONDS, tell)
        limit.daemon = True
        limit.start()

        def job():
            try:
                # A sync that closed the app isn't repeated behind your back either.
                if self._in_background() and not self._was_interrupted() and self._claim():
                    try:
                        self.run(background=True)
                    finally:
                        self._release()
            finally:
                limit.cancel()
                tell()

        self.runner(job)

    def _claim(self):
        """Waits for a sync already going: it may have started before this workout was saved."""
        with self._lock:
            if not self._lock.wait_for(lambda: not self._running, timeout=BACKGROUND_SECONDS):
                return False
            self._running = True
            return True

    # Syncing ---------------------------------------------------------------
    def run(self, background=False):
        """One sync. In the background it leaves no trace when it fails: the phone is
        often locked then and Apple Health unreadable, and opening the app syncs anyway."""
        db = self.session_factory()
        try:
            try:
                if self.source.needs_authorization():
                    self._connected = False
                    return {"added": 0, "skipped": 0, "error": "not connected"}
                self._connected = True
                permission_error = None
            except Exception as error:  # noqa: BLE001 — reported below like any other bridge failure
                permission_error = error
            state = db.query(HealthSyncState).first()
            if state is None:
                state = HealthSyncState()
                db.add(state)
            if not background:
                state.sync_started_at = self._utc_now()
            db.commit()
            newest_id = db.query(func.max(Activity.id)).scalar() or 0
            result = {"added": 0, "skipped": 0}
            try:
                if permission_error:
                    raise permission_error
                self._check_history(db, state)
                empty = 0
                while True:
                    asked_from = state.anchor
                    summaries, next_anchor = self.source.workouts_since(state.anchor, BATCH)
                    for summary in sorted(summaries, key=lambda s: s["start"]):
                        w = _workout(summary)
                        if _already_there(db, w):
                            result["skipped"] += 1
                            continue
                        stream = _stream(summary, self.source.workout_samples(summary))
                        if parser.persist_apple_workout(db, w, stream):
                            result["added"] += 1
                        else:
                            result["skipped"] += 1
                    # Kept after every batch: a sync cut off later starts from here.
                    state.anchor = next_anchor
                    db.commit()
                    empty = 0 if summaries else empty + 1
                    if empty and (next_anchor == asked_from or empty >= EMPTY_BATCHES):
                        break
                self._late_routes(db, newest_id)
                parser.record_resting_hr(
                    db, self.source.resting_heart_rates(training_rules.RESTING_HR_WINDOW_DAYS)
                )
            except Exception as error:  # noqa: BLE001 — any bridge failure is reported, never raised
                db.rollback()
                if background:
                    print(f"Background sync: {error!r}", file=sys.stderr)
                    return {**result, "error": str(error)}
                # The anchor stays after the last finished batch: the next sync
                # asks again from there, and what this one saved is skipped.
                state.last_error = str(error)
                state.last_error_detail = f"{self.now().astimezone(timezone.utc):%Y-%m-%d %H:%M:%S} UTC\n{traceback.format_exc()}"
                # Printed so the phone's system log has it too (Console.app on a Mac).
                print(state.last_error_detail, file=sys.stderr)
                state.sync_started_at = None
                db.commit()
                return {**result, "error": str(error)}
            state.last_sync_at = self._utc_now()
            state.last_added = result["added"]
            state.last_error = None
            state.last_error_detail = None
            state.sync_started_at = None
            db.commit()
            return result
        finally:
            db.close()

    def _check_history(self, db, state):
        """Reads from the start again once more history is shared than before (iOS 27).

        A saved anchor never brings workouts that were hidden when it was made.
        The ones already here are skipped."""
        try:
            shared_from = self.source.history_limit() or 0
        except Exception as error:  # noqa: BLE001 — not knowing it is no reason not to sync
            print(f"Apple Health history: {error!r}", file=sys.stderr)
            return
        if state.history_from is None or shared_from < state.history_from:
            state.anchor = None
        state.history_from = shared_from
        db.commit()

    def _late_routes(self, db, newest_id):
        """Fills in routes Apple Health saved after the workout was synced.

        `newest_id` leaves out what this sync just added: it was asked a moment ago.
        """
        recent = (
            db.query(Activity, ActivityStream)
            .join(ActivityStream, ActivityStream.activity_id == Activity.id)
            .filter(
                Activity.id <= newest_id,
                Activity.source == "apple_health",
                Activity.activity_type.in_(ROUTE_TYPES),
                Activity.start_time >= self._utc_now() - LATE_ROUTE_WINDOW,
            )
        )
        for activity, stream in recent:
            if _has_route(stream.stream_data):
                continue
            start, end = (t.replace(tzinfo=timezone.utc).timestamp() for t in (activity.start_time, activity.end_time))
            for summary in self.source.workouts_between(start, end):
                w = _workout(summary)
                if (w["activity_type"], w["start_time"]) != (activity.activity_type, activity.start_time):
                    continue
                if not self.source.workout_route(summary):
                    continue
                # Read whole, so it equals a workout whose route was there from the start.
                data = _stream(summary, self.source.workout_samples(summary))
                stream.stream_data = data
                if any(v is not None for v in data["elevation"]):
                    activity.elevation_gain_meters = analytics.elevation_gain_from_stream(data["time"], data["elevation"])
                db.commit()
                break

    def _utc_now(self):
        return self.now().astimezone(timezone.utc).replace(tzinfo=None)

    # Status ----------------------------------------------------------------
    def _was_interrupted(self):
        db = self.session_factory()
        try:
            state = db.query(HealthSyncState).first()
            with self._lock:
                return bool(state and state.sync_started_at) and not self._running
        finally:
            db.close()

    def _needs_authorization(self, state):
        if not self._connected:
            try:
                self._connected = not self.source.needs_authorization()
            except Exception:  # noqa: BLE001 — a page still opens; an earlier sync means you connected
                return not (state and state.last_sync_at)
        return not self._connected

    def status(self):
        db = self.session_factory()
        try:
            state = db.query(HealthSyncState).first()
            with self._lock:
                running = self._running
            return {
                "running": running,
                "workouts": db.query(func.count(Activity.id)).scalar(),
                "needs_authorization": self._needs_authorization(state),
                "last_sync_at": state.last_sync_at if state else None,
                "last_added": state.last_added if state else None,
                "history_from": state.history_from if state else None,
                "last_error": state.last_error if state else None,
                "last_error_detail": state.last_error_detail if state else None,
                # Started and never finished, and not running now: the phone closed the app mid-sync.
                "interrupted": bool(state and state.sync_started_at) and not running,
            }
        finally:
            db.close()
