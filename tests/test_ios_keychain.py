"""The API key on the iPhone lives in the iOS Keychain (M5, #49; AC-01 on the phone).

The Security framework itself only exists on a phone, so these tests drive the
keychain logic through a fake Security API with the same status codes. The real
adapter is checked by eye on the iOS simulator.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mobile"))

from distrava import keychain  # noqa: E402
from distrava.config import phone_config  # noqa: E402

from app.coach.keystore import KeystoreUnavailable, MemoryKeystore  # noqa: E402

KEY = "sk-ant-test-" + "a" * 30


class FakeSecurity:
    """Stands in for SecItemCopyMatching / SecItemAdd / SecItemDelete."""

    def __init__(self, fail=None):
        self.items = {}
        self.fail = fail or {}
        self.accessible = None

    def copy(self, service, account):
        if "copy" in self.fail:
            return self.fail["copy"], None
        data = self.items.get((service, account))
        return (keychain.SUCCESS, data) if data is not None else (keychain.ITEM_NOT_FOUND, None)

    def add(self, service, account, data, accessible):
        if "add" in self.fail:
            return self.fail["add"]
        if (service, account) in self.items:
            return keychain.DUPLICATE_ITEM
        self.items[(service, account)] = data
        self.accessible = accessible
        return keychain.SUCCESS

    def delete(self, service, account):
        if "delete" in self.fail:
            return self.fail["delete"]
        return keychain.SUCCESS if self.items.pop((service, account), None) is not None else keychain.ITEM_NOT_FOUND


def test_nothing_saved_reads_as_no_key():
    assert keychain.IOSKeychain(FakeSecurity()).get() is None


def test_a_saved_key_reads_back():
    store = keychain.IOSKeychain(FakeSecurity())

    store.set(KEY)

    assert store.get() == KEY


def test_saving_again_replaces_the_key():
    store = keychain.IOSKeychain(FakeSecurity())
    store.set(KEY)

    store.set(KEY[:-1] + "b")

    assert store.get() == KEY[:-1] + "b"


def test_the_key_stays_on_this_device():
    # Not in iCloud Keychain or device backups, and readable once the phone has
    # been unlocked after a restart.
    sec = FakeSecurity()

    keychain.IOSKeychain(sec).set(KEY)

    assert sec.accessible == keychain.THIS_DEVICE_AFTER_FIRST_UNLOCK


def test_a_bad_key_is_refused_and_nothing_is_stored():
    sec = FakeSecurity()

    with pytest.raises(ValueError):
        keychain.IOSKeychain(sec).set("too short")

    assert sec.items == {}


def test_removing_the_key_forgets_it():
    store = keychain.IOSKeychain(FakeSecurity())
    store.set(KEY)

    store.delete()

    assert store.get() is None


def test_removing_when_nothing_is_saved_is_fine():
    keychain.IOSKeychain(FakeSecurity()).delete()


@pytest.mark.parametrize("call", ["copy", "add", "delete"])
def test_keychain_errors_refuse_instead_of_falling_back(call):
    # -34018: the app has no keychain access. The key must then not be saved
    # anywhere else (AC-01), so the error reaches the Settings page.
    sec = FakeSecurity(fail={call: -34018})
    store = keychain.IOSKeychain(sec)

    with pytest.raises(KeystoreUnavailable):
        if call == "copy":
            store.get()
        elif call == "add":
            store.set(KEY)
        else:
            store.delete()

    assert sec.items == {}


def test_phone_config_uses_the_ios_keychain_and_the_real_provider(tmp_path):
    config = phone_config(tmp_path / "fitness.db", env={})

    assert config["LAYOUT"] == "phone"
    assert config["DATABASE_URL"] == f"sqlite:///{tmp_path / 'fitness.db'}"
    assert isinstance(config["KEYSTORE"], keychain.IOSKeychain)
    assert "PROVIDER_FACTORY" not in config


def test_the_fake_coach_is_only_for_simulator_checks(tmp_path):
    config = phone_config(tmp_path / "fitness.db", env={"DISTRAVA_FAKE_COACH": "1"})

    assert isinstance(config["KEYSTORE"], MemoryKeystore)
    assert callable(config["PROVIDER_FACTORY"])
