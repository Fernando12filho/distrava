"""The iPhone release script (M5, #51): build, sign and upload to TestFlight.

Only the decisions are tested here; the upload itself needs an Apple Developer
account and runs on the Mac outside the sandbox.
"""

import importlib.util
import plistlib
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("release_ios", ROOT / "scripts" / "release_ios.py")
release_ios = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_ios)

ENV = {"DISTRAVA_TEAM_ID": "ABCDE12345", "ASC_KEY_ID": "KEY123ABCD", "ASC_ISSUER_ID": "issuer-uuid"}


def _settings(tmp_path, env=ENV):
    key = tmp_path / ".appstoreconnect" / "private_keys" / f"AuthKey_{env['ASC_KEY_ID']}.p8"
    key.parent.mkdir(parents=True)
    key.write_text("not a real key")
    return release_ios.settings_from(env, home=tmp_path)


def test_settings_come_from_the_environment_and_the_key_from_its_usual_folder(tmp_path):
    settings = _settings(tmp_path)

    assert settings["team_id"] == "ABCDE12345"
    assert settings["key_path"] == tmp_path / ".appstoreconnect" / "private_keys" / "AuthKey_KEY123ABCD.p8"


def test_without_a_key_xcode_signs_with_your_logged_in_account(tmp_path):
    settings = release_ios.settings_from({"DISTRAVA_TEAM_ID": "ABCDE12345"}, home=tmp_path)
    archive, upload = release_ios.xcode_commands(settings, Path("/p/D.xcodeproj"), Path("/b/D.xcarchive"), Path("/b/o.plist"), Path("/b/e"))

    for command in (archive, upload):
        assert "-allowProvisioningUpdates" in command
        assert not any(arg.startswith("-authenticationKey") for arg in command)


def test_the_team_is_always_needed(tmp_path):
    with pytest.raises(release_ios.ReleaseError) as error:
        release_ios.settings_from({}, home=tmp_path)

    assert "DISTRAVA_TEAM_ID" in str(error.value)
    assert "docs/ios-release.md" in str(error.value)


def test_a_half_set_api_key_is_named(tmp_path):
    with pytest.raises(release_ios.ReleaseError) as error:
        release_ios.settings_from({"DISTRAVA_TEAM_ID": "ABCDE12345", "ASC_KEY_ID": "KEY123ABCD"}, home=tmp_path)

    assert "ASC_ISSUER_ID" in str(error.value)


def test_a_missing_key_file_is_reported(tmp_path):
    with pytest.raises(release_ios.ReleaseError, match="AuthKey_KEY123ABCD.p8"):
        release_ios.settings_from(ENV, home=tmp_path)


def test_build_numbers_always_go_up():
    # App Store Connect refuses a build number it has seen before.
    earlier = release_ios.build_number(datetime(2026, 12, 1, 15, 30, tzinfo=timezone.utc))
    later = release_ios.build_number(datetime(2026, 12, 1, 15, 31, tzinfo=timezone.utc))

    assert earlier == "202612011530"
    assert int(later) > int(earlier)


def test_the_export_uploads_to_app_store_connect_with_automatic_signing():
    options = plistlib.loads(release_ios.export_options_plist("ABCDE12345"))

    assert options["method"] == "app-store-connect"
    assert options["destination"] == "upload"
    assert options["teamID"] == "ABCDE12345"
    assert options["signingStyle"] == "automatic"


def test_archive_and_upload_sign_with_the_api_key(tmp_path):
    settings = _settings(tmp_path)
    archive, upload = release_ios.xcode_commands(settings, Path("/p/Distrava.xcodeproj"), Path("/b/D.xcarchive"), Path("/b/opts.plist"), Path("/b/export"))

    assert archive[:2] == ["xcodebuild", "archive"]
    assert "Release" in archive and "generic/platform=iOS" in archive
    assert "DEVELOPMENT_TEAM=ABCDE12345" in archive
    assert upload[:2] == ["xcodebuild", "-exportArchive"]
    for command in (archive, upload):
        assert "-allowProvisioningUpdates" in command
        assert command[command.index("-authenticationKeyID") + 1] == "KEY123ABCD"
        assert command[command.index("-authenticationKeyIssuerID") + 1] == "issuer-uuid"
        assert command[command.index("-authenticationKeyPath") + 1] == str(settings["key_path"])


def test_build_output_is_linked_outside_the_icloud_desktop(tmp_path):
    # Inside the iCloud-synced Desktop, Apple's code signing fails.
    root, target = tmp_path / "repo", tmp_path / "Developer" / "distrava-build"
    root.mkdir()

    release_ios.ensure_build_link(root, target)

    assert (root / "build").is_symlink()
    assert (root / "build").resolve() == target.resolve()
    assert target.is_dir()


def test_an_existing_link_is_left_alone(tmp_path):
    root, target = tmp_path / "repo", tmp_path / "elsewhere"
    root.mkdir()
    target.mkdir()
    (root / "build").symlink_to(target)

    release_ios.ensure_build_link(root, tmp_path / "Developer" / "distrava-build")

    assert (root / "build").resolve() == target.resolve()


def test_a_real_build_folder_is_refused_with_the_reason(tmp_path):
    root = tmp_path / "repo"
    (root / "build").mkdir(parents=True)

    with pytest.raises(release_ios.ReleaseError, match="iCloud"):
        release_ios.ensure_build_link(root, tmp_path / "Developer" / "distrava-build")


XCODE_LOGIN_EXPIRED = """\
/x/Distrava.xcodeproj: error: No profiles for 'com.example.app' were found: Xcode couldn't find any iOS App Development provisioning profiles matching 'com.example.app'. (in target 'Distrava' from project 'Distrava')
/x/Distrava.xcodeproj: error: The operation couldn't be completed. Unable to log in with account 'someone@example.com'. The login details for account 'someone@example.com' were rejected. (in target 'Distrava' from project 'Distrava')
** ARCHIVE FAILED **
"""


def test_a_failed_build_shows_its_errors_not_a_traceback():
    report = release_ios.explain_failure(XCODE_LOGIN_EXPIRED)

    assert "No profiles for 'com.example.app'" in report
    assert "Unable to log in with account" in report


def test_an_expired_xcode_login_says_how_to_fix_it():
    report = release_ios.explain_failure(XCODE_LOGIN_EXPIRED)

    assert "Xcode → Settings → Accounts" in report
    assert "API key" in report


def test_a_missing_app_record_says_to_create_it():
    # Xcode only says "Error Downloading App Information"; the cause is in its
    # distribution log: App Store Connect has no app for this bundle ID.
    report = release_ios.explain_failure("error: exportArchive Error Downloading App Information\n** EXPORT FAILED **\n")

    assert "App Store Connect" in report
    assert "New App" in report


def test_an_unknown_failure_points_to_the_full_log():
    report = release_ios.explain_failure("something odd\n** ARCHIVE FAILED **\n")

    assert "full log" in report


def test_only_committed_code_is_released():
    assert release_ios.is_clean("")
    assert not release_ios.is_clean(" M app/routes.py\n")
    assert not release_ios.is_clean("?? new_file.py\n")


# Apple Health (M5 #53): the build is signed with the HealthKit entitlement and
# says why it reads Apple Health; without both, iOS refuses to ask.


def test_the_archive_is_signed_with_the_healthkit_entitlements(tmp_path):
    settings = release_ios.settings_from({"DISTRAVA_TEAM_ID": "ABCDE12345"}, home=tmp_path)
    archive, _ = release_ios.xcode_commands(settings, Path("/p/D.xcodeproj"), Path("/b/D.xcarchive"), Path("/b/o.plist"), Path("/b/e"))

    assert f"CODE_SIGN_ENTITLEMENTS={ROOT / 'mobile' / 'Distrava.entitlements'}" in archive


def test_the_entitlements_allow_reading_apple_health_in_the_background():
    entitlements = plistlib.loads((ROOT / "mobile" / "Distrava.entitlements").read_bytes())

    assert entitlements["com.apple.developer.healthkit"] is True
    assert entitlements["com.apple.developer.healthkit.access"] == []
    assert entitlements["com.apple.developer.healthkit.background-delivery"] is True


def test_the_app_says_why_it_reads_apple_health_and_that_it_never_writes():
    # App Store Connect refuses an upload with the HealthKit entitlement unless
    # both sentences are there, even for an app that only reads (found on the
    # first Health build, 2026-12-04). iOS shows the update one only to apps
    # that ask to write, which Distrava never does.
    import tomllib

    ios = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["briefcase"]["app"]["distrava"]["iOS"]

    assert "workouts" in ios["info"]["NSHealthShareUsageDescription"]
    assert "never writes" in ios["info"]["NSHealthUpdateUsageDescription"]


def test_a_missing_purpose_string_names_the_key_and_where_it_goes():
    report = release_ios.explain_failure(
        "error: exportArchive Missing purpose string in Info.plist. ... should contain a "
        "NSHealthUpdateUsageDescription key with a user-facing purpose string\n"
    )

    assert "NSHealthUpdateUsageDescription" in report
    assert "pyproject.toml" in report


def test_every_build_carries_the_info_settings_from_pyproject(tmp_path):
    # `briefcase update` keeps the Info.plist it made at `create`, so a setting
    # added later would otherwise never reach the phone.
    plist = tmp_path / "Distrava-Info.plist"
    plist.write_bytes(plistlib.dumps({"CFBundleName": "Distrava"}))

    release_ios.apply_info(plist, ROOT / "pyproject.toml")

    written = plistlib.loads(plist.read_bytes())
    assert written["CFBundleName"] == "Distrava"
    assert "workouts" in written["NSHealthShareUsageDescription"]


# Which version is on the phone (#75) -------------------------------------------


def _repo(tmp_path):
    import subprocess

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-b", "dev")
    git("commit", "--allow-empty", "-m", "first")
    return git


def test_a_build_records_the_branch_and_commit_it_came_from(tmp_path):
    import json
    import subprocess

    _repo(tmp_path)
    head = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()

    release_ios.write_build_info(tmp_path, tmp_path / "_build.json", "202612042101")

    assert json.loads((tmp_path / "_build.json").read_text()) == {"branch": "dev", "commit": head, "build": "202612042101"}


def test_a_build_from_no_branch_names_only_the_commit(tmp_path):
    import json

    git = _repo(tmp_path)
    git("checkout", "--detach")

    release_ios.write_build_info(tmp_path, tmp_path / "_build.json", "202612042101")

    assert json.loads((tmp_path / "_build.json").read_text())["branch"] is None


def test_the_recorded_version_is_never_committed():
    # Otherwise every release would leave the repo with uncommitted changes and
    # the next one would refuse to start.
    assert "/mobile/distrava/_build.json" in (ROOT / ".gitignore").read_text().splitlines()
