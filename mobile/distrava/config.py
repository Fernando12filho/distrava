"""What the phone app hands to create_app. No Toga here, so it can be tested on a Mac."""

import json
import time
from datetime import datetime
from pathlib import Path

from distrava.healthkit import IOSHealthKit
from distrava.keychain import IOSKeychain


# Written by scripts/release_ios.py; missing when the app wasn't built by it.
BUILD_INFO = Path(__file__).resolve().parent / "_build.json"


def _build_version(path):
    """DS-26: "dev · 2b8e6c0 · Dec 4" and TestFlight's build number, for More."""
    try:
        info = json.loads(Path(path).read_text())
        built = datetime.strptime(info["build"], "%Y%m%d%H%M")
        parts = [info["branch"], info["commit"], f"{built:%b} {built.day}"]
    except (OSError, ValueError, KeyError, TypeError):
        # Only a label: a missing or damaged record must never stop the app opening.
        return None
    return {"label": " · ".join(p for p in parts if p), "build": info["build"]}


def phone_config(db_path, env, build_info=BUILD_INFO):
    config = {
        "DATABASE_URL": f"sqlite:///{db_path}",
        # Phone screens are their own templates (DS-14); desktop is untouched.
        "LAYOUT": "phone",
        # AC-01 on the phone: the key lives in the iOS Keychain (#49).
        "KEYSTORE": IOSKeychain(),
        # M5 #53: workouts arrive from Apple Health, read-only.
        "HEALTH_SOURCE": IOSHealthKit(),
        "BUILD_VERSION": _build_version(build_info),
    }
    if env.get("DISTRAVA_FAKE_COACH") == "1":
        config.update(_fake_coach())
    return config


def _fake_coach():
    """For simulator checks only: streams a canned answer, no key, no network call."""
    from app.coach.keystore import MemoryKeystore
    from app.coach.providers import FakeProvider

    class SlowFake(FakeProvider):
        # Words arrive with a pause, like a real model, so streaming is visible.
        def complete(self, task, system, messages, tools=None, on_text=None):
            def slow(piece):
                time.sleep(0.08)
                on_text(piece)

            return super().complete(task, system, messages, tools, slow if on_text else None)

    reply = {
        "text": (
            "This answer comes from the fake coach used for simulator checks. Each word is "
            "sent to the phone as it is written, the same way the real coach streams. "
            "Nothing here was planned or changed."
        )
    }
    keystore = MemoryKeystore()
    keystore.set("fake-coach-key-not-a-real-one")
    return {"KEYSTORE": keystore, "PROVIDER_FACTORY": lambda key: SlowFake([reply] * 8)}
