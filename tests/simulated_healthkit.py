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

    # Authorization -------------------------------------------------------
    def needs_authorization(self):
        return not self.authorized

    def request_authorization(self):
        self.authorized = True

    # Workouts --------------------------------------------------------------
    def workouts_since(self, anchor):
        """Workouts added after `anchor` (None: all), and the anchor to ask with next."""
        self.anchors_asked.append(anchor)
        seen = int(anchor.decode()) if anchor else 0
        return [self._summary(i, w) for i, w in enumerate(self.workouts) if i >= seen], str(len(self.workouts)).encode()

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
        if summary["uuid"] in self.fail_samples_for:
            raise RuntimeError("HealthKit query failed")
        w = self.workouts[int(summary["uuid"].split("-")[1])]
        samples = {"hr": [], "distance": [], "route": []}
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

    # Resting heart rate ------------------------------------------------------
    def resting_heart_rates(self, days):
        return self.resting
