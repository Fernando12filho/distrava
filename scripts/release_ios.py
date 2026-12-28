"""Build Distrava for iPhone and upload it to TestFlight (M5, #51).

    python scripts/release_ios.py             # test, build, sign, upload
    python scripts/release_ios.py --dry-run   # print the steps only

Runs on the Mac, outside ai-jail: Xcode needs the login keychain and the
network to sign and upload. Settings come from the environment, never from
the repo; docs/ios-release.md explains each one.
"""

import argparse
import json
import os
import plistlib
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
XCODE_DIR = ROOT / "build" / "distrava" / "ios" / "xcode"
PROJECT = XCODE_DIR / "Distrava.xcodeproj"
INFO_PLIST = XCODE_DIR / "Distrava" / "Distrava-Info.plist"
OUT = ROOT / "build" / "release"
KEY_SETTINGS = ("ASC_KEY_ID", "ASC_ISSUER_ID")
DOCS = "docs/ios-release.md"
# HealthKit, read-only, with background delivery (M5 #53, #54). Briefcase's
# Xcode project has no entitlements file, so it is applied when signing.
ENTITLEMENTS = ROOT / "mobile" / "Distrava.entitlements"
# Packaged with the phone shell, so More can say which version is running (#75).
BUILD_INFO = ROOT / "mobile" / "distrava" / "_build.json"


class ReleaseError(Exception):
    pass


def settings_from(env, home):
    if not env.get("DISTRAVA_TEAM_ID"):
        raise ReleaseError(f"missing setting: DISTRAVA_TEAM_ID (see {DOCS})")
    key_settings = [name for name in KEY_SETTINGS if env.get(name)]
    if not key_settings:
        # No API key: Xcode signs and uploads with the account you're logged into.
        return {"team_id": env["DISTRAVA_TEAM_ID"], "key_id": None}
    missing = [name for name in KEY_SETTINGS if not env.get(name)]
    if missing:
        raise ReleaseError(f"an API key needs all of its settings; missing: {', '.join(missing)} (see {DOCS})")
    key_id = env["ASC_KEY_ID"]
    # Xcode's own default place for App Store Connect keys.
    key_path = Path(env.get("ASC_KEY_PATH") or home / ".appstoreconnect" / "private_keys" / f"AuthKey_{key_id}.p8")
    if not key_path.is_file():
        raise ReleaseError(f"App Store Connect key not found: {key_path} (see {DOCS})")
    return {"team_id": env["DISTRAVA_TEAM_ID"], "key_id": key_id, "issuer_id": env["ASC_ISSUER_ID"], "key_path": key_path}


def build_number(now):
    """App Store Connect refuses a build number it has seen; a UTC timestamp only grows
    and also says when the build was made."""
    return now.astimezone(timezone.utc).strftime("%Y%m%d%H%M")


def export_options_plist(team_id):
    return plistlib.dumps(
        {
            "method": "app-store-connect",
            "destination": "upload",
            "teamID": team_id,
            "signingStyle": "automatic",
            # The script sets the build number itself, so Xcode must not change it.
            "manageAppVersionAndBuildNumber": False,
        }
    )


def _auth(settings):
    if settings["key_id"] is None:
        return ["-allowProvisioningUpdates"]
    return [
        "-allowProvisioningUpdates",
        "-authenticationKeyPath", str(settings["key_path"]),
        "-authenticationKeyID", settings["key_id"],
        "-authenticationKeyIssuerID", settings["issuer_id"],
    ]


def xcode_commands(settings, project, archive, options, export_dir):
    archive_cmd = [
        "xcodebuild", "archive",
        "-project", str(project),
        "-scheme", "Distrava",
        "-configuration", "Release",
        "-destination", "generic/platform=iOS",
        "-archivePath", str(archive),
        f"DEVELOPMENT_TEAM={settings['team_id']}",
        "CODE_SIGN_STYLE=Automatic",
        f"CODE_SIGN_ENTITLEMENTS={ENTITLEMENTS}",
        *_auth(settings),
    ]
    upload_cmd = [
        "xcodebuild", "-exportArchive",
        "-archivePath", str(archive),
        "-exportOptionsPlist", str(options),
        "-exportPath", str(export_dir),
        *_auth(settings),
    ]
    return archive_cmd, upload_cmd


def apply_info(plist_path, pyproject_path):
    """Writes pyproject's iOS `info` settings into the Xcode project's Info.plist."""
    import tomllib

    info = tomllib.loads(Path(pyproject_path).read_text())["tool"]["briefcase"]["app"]["distrava"]["iOS"].get("info", {})
    plist = plistlib.loads(Path(plist_path).read_bytes())
    plist.update(info)
    Path(plist_path).write_bytes(plistlib.dumps(plist))


def ensure_build_link(root, target):
    """Briefcase writes to <repo>/build; inside the iCloud-synced Desktop, Apple's
    code signing rejects the file attributes iCloud adds, so build/ must point
    outside it."""
    link = root / "build"
    if link.is_symlink():
        return
    if link.exists():
        raise ReleaseError(
            f"{link} is a real folder; on the iCloud-synced Desktop code signing fails. "
            f"Remove it and run again: it becomes a link to {target} (see {DOCS})"
        )
    target.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)


def write_build_info(root, path, number):
    """Records the branch and commit being built: the phone has no git to ask."""

    def git(*args):
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()

    # Empty when building a bare commit rather than a branch.
    branch = git("branch", "--show-current") or None
    info = {"branch": branch, "commit": git("rev-parse", "--short=7", "HEAD"), "build": number}
    Path(path).write_text(json.dumps(info))
    return info


def is_clean(porcelain_status):
    return porcelain_status.strip() == ""


# Known causes, matched on Xcode's own wording, with what to do about them.
_HINTS = [
    (
        "Unable to log in with account",
        "Xcode's saved Apple login has expired: open Xcode → Settings → Accounts and sign in "
        "again, then run this again. If it keeps happening, use an App Store Connect API key "
        f"instead ({DOCS}): it doesn't expire like the Xcode login.",
    ),
    (
        # Seen 2026-12-01: the distribution log said missingApp(bundleId: ...).
        "Error Downloading App Information",
        "Usually App Store Connect has no app record for this bundle ID yet: "
        "appstoreconnect.apple.com → Apps → + → New App, pick the bundle ID, then upload "
        f"again ({DOCS}). The archive is already built; only the export step needs rerunning.",
    ),
    (
        # Seen 2026-12-04: required for the HealthKit entitlement even when the app only reads.
        "Missing purpose string",
        "Apple wants a sentence for a permission the app could ask for. Add the key Xcode names "
        "above under [tool.briefcase.app.distrava.iOS.info] in pyproject.toml, commit, and run "
        "this again; every build copies those settings into Info.plist.",
    ),
    (
        "No Accounts",
        f"Xcode has no Apple account: add it in Xcode → Settings → Accounts, or use an API key ({DOCS}).",
    ),
]


def explain_failure(output):
    """Xcode's verdict sits among thousands of lines; show only the errors and a way out."""
    errors = sorted({line.strip() for line in output.splitlines() if "error:" in line})
    lines = ["Xcode failed with:"] + [f"  {e}" for e in errors] if errors else ["Xcode failed without an error line."]
    hints = [hint for marker, hint in _HINTS if marker in output]
    lines += [""] + hints if hints else ["", "Not a known cause: the full log has every line."]
    return "\n".join(lines)


def _run(command, dry_run):
    print("$ " + " ".join(command), flush=True)
    if not dry_run:
        subprocess.run(command, cwd=ROOT, check=True)


def _run_xcode(command, log_path, dry_run):
    print("$ " + " ".join(command), flush=True)
    if dry_run:
        return
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "w") as log:
        result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode != 0:
        print(explain_failure(log_path.read_text(errors="replace")))
        sys.exit(f"release_ios: stopped. The full log is {log_path}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print the steps without running them")
    parser.add_argument("--skip-tests", action="store_true", help="don't run the test suite first")
    args = parser.parse_args(argv)

    try:
        settings = settings_from(os.environ, Path.home())
        ensure_build_link(ROOT, Path.home() / "Developer" / "distrava-build")
    except ReleaseError as error:
        sys.exit(f"release_ios: {error}")

    status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout
    if not is_clean(status) and not args.dry_run:
        sys.exit("release_ios: commit your changes first, so every build matches a commit")

    number = build_number(datetime.now(timezone.utc))
    archive = OUT / f"Distrava-{number}.xcarchive"
    options = OUT / "ExportOptions.plist"
    archive_cmd, upload_cmd = xcode_commands(settings, PROJECT, archive, options, OUT / f"export-{number}")
    briefcase = [sys.executable, "-m", "briefcase"]

    if not args.skip_tests:
        _run([sys.executable, "-m", "pytest", "-q"], args.dry_run)
    if not PROJECT.exists():
        _run([*briefcase, "create", "iOS", "--no-input"], args.dry_run)
    # Before Briefcase copies the sources into the Xcode project.
    if not args.dry_run:
        built = write_build_info(ROOT, BUILD_INFO, number)
        print(f"Building {built['branch'] or 'no branch'} at {built['commit']}, build {number}", flush=True)
    # -r: requirements too, so a changed dependency can't ship stale.
    _run([*briefcase, "update", "iOS", "-r", "--no-input"], args.dry_run)
    _run(["plutil", "-replace", "CFBundleVersion", "-string", number, str(INFO_PLIST)], args.dry_run)
    if not args.dry_run:
        apply_info(INFO_PLIST, ROOT / "pyproject.toml")
    if not args.dry_run:
        OUT.mkdir(parents=True, exist_ok=True)
        options.write_bytes(export_options_plist(settings["team_id"]))
    print("Archiving for iPhone (a few minutes)…", flush=True)
    _run_xcode(archive_cmd, OUT / f"archive-{number}.log", args.dry_run)
    print("Uploading to App Store Connect…", flush=True)
    _run_xcode(upload_cmd, OUT / f"upload-{number}.log", args.dry_run)
    if args.dry_run:
        print("Dry run: nothing was built or uploaded.")
    else:
        print(f"Build {number} uploaded. TestFlight shows it after Apple's processing, usually 5–30 minutes.")


if __name__ == "__main__":
    main()
