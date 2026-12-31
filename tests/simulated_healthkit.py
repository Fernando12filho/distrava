"""A stand-in for the phone's Apple Health (HealthKit), for sync simulations.

It serves the same workouts tests/simulated_export.py writes into an export,
in the shape the iPhone bridge (mobile/distrava/healthkit.py) hands over:
plain numbers, times as seconds since 1970 (UTC), distances in metres. So a
workout synced from the phone can be compared with the same workout imported
from export.zip.
"""

from datetime import timedelta, timezone

from simulated_export import PHONE

ACTIVITY_CODES = {"Run": 37, "Walk": 52, "Cycle": 13, "Strength": 50, "Functional": 20, "Cooldown": 80}


def _epoch(moment, offset_hours):
    return moment.replace(tzinfo=timezone(timedelta(hours=offset_hours))).timestamp()


class FakeHealthKit:
    def __init__(self, workouts=(), resting=(), authorized=True):
        self.workouts = list(workouts)
        self.resting = list(resting)
        self.authorized = authorized
        self.anchors_asked = []
        self.samples_asked = []
        self.fail_samples_for = set()
        # The phone closing the app mid-sync: raised from workout_samples.
        self.crash_samples_for = set()
        self.crash_with = None
        self.limits_asked = []
        # GPS points by workout: Apple Health can save them after the workout itself.
        self.routes = {}
        self.routes_asked = []
        # iOS 27: only data since this moment is shared (epoch seconds; None: everything).
        self.shared_since = None

    # Authorization -------------------------------------------------------
    def needs_authorization(self):
        return not self.authorized

    def request_authorization(self):
        self.authorized = True

    def history_limit(self):
        return self.shared_since

    # Workouts --------------------------------------------------------------
    def workouts_since(self, anchor, limit=None):
        """Up to `limit` workouts added after `anchor` (None: from the start), and
        the anchor to ask with next, as HealthKit's anchored query answers."""
        self.anchors_asked.append(anchor)
        self.limits_asked.append(limit)
        seen = int(anchor.decode()) if anchor else 0
        upto = len(self.workouts) if limit is None else min(len(self.workouts), seen + limit)
        found = [self._summary(i, self.workouts[i]) for i in range(seen, upto)]
        # Like the phone: what isn't shared is left out without a word, and the anchor still moves past it.
        return [s for s in found if self.shared_since is None or s["end"] >= self.shared_since], str(upto).encode()

    def _summary(self, index, w):
        start = _epoch(w.start, w.offset_hours)
        return {
            "uuid": f"uuid-{index}",
            "activity_code": ACTIVITY_CODES[w.kind],
            "start": start,
            "end": start + w.minutes * 60,
            "duration_seconds": w.minutes * 60,
            "distance_meters": w.km * 1000 if w.km else None,
            "avg_hr": w.avg_hr,
            "max_hr": w.avg_hr + 20 if w.avg_hr else None,
            "source_name": w.device,
            "utc_offset_minutes": w.offset_hours * 60,
        }

    def workout_samples(self, summary):
        self.samples_asked.append(summary["uuid"])
        if summary["uuid"] in self.crash_samples_for:
            raise self.crash_with()
        if summary["uuid"] in self.fail_samples_for:
            raise RuntimeError("HealthKit query failed")
        w = self.workouts[int(summary["uuid"].split("-")[1])]
        samples = {"hr": [], "distance": [], "route": self.routes.get(summary["uuid"], [])}
        if not w.samples:
            return samples
        start = summary["start"]
        span = w.minutes * 60
        steps = max(2, int(w.minutes))
        step = span / steps
        for n in range(steps):
            at = start + step * n
            samples["hr"].append((at, w.avg_hr or 140))
            if w.km:
                samples["distance"].append((at, round(w.km / steps, 5) * 1000, w.device))
        if w.phone_km:
            chunk = span / 3
            for n in range(3):
                samples["distance"].append((start + chunk * n + 7, round(w.phone_km / 3, 5) * 1000, PHONE))
        return samples

    def workouts_between(self, start, end):
        summaries = [self._summary(i, w) for i, w in enumerate(self.workouts)]
        return [s for s in summaries if s["start"] < end and s["end"] > start]

    def workout_route(self, summary):
        self.routes_asked.append(summary["uuid"])
        return self.routes.get(summary["uuid"], [])

    # Resting heart rate ------------------------------------------------------
    def resting_heart_rates(self, days):
        return self.resting
