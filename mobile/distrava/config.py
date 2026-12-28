"""What the phone app hands to create_app. No Toga here, so it can be tested on a Mac."""

import time

from distrava.healthkit import IOSHealthKit
from distrava.keychain import IOSKeychain


def phone_config(db_path, env):
    config = {
        "DATABASE_URL": f"sqlite:///{db_path}",
        # Phone screens are their own templates (DS-14); desktop is untouched.
        "LAYOUT": "phone",
        # AC-01 on the phone: the key lives in the iOS Keychain (#49).
        "KEYSTORE": IOSKeychain(),
        # M5 #53: workouts arrive from Apple Health, read-only.
        "HEALTH_SOURCE": IOSHealthKit(),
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
