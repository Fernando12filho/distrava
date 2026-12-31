# Distrava on your iPhone: TestFlight setup and releases

Builds reach the phone through TestFlight internal testing: no App Review,
the TestFlight app installs each new build by itself, and a build lasts 90
days. `scripts/release_ios.py` builds, signs and uploads.

The app ships under the app ID `com.fernandomelo.distrava`, which the earlier
native app registered (HealthKit and background delivery already on it), as
version 2.0 so its builds sort after that app's 1.0. That app was installed
from Xcode, not TestFlight, so its App Store Connect record had to be created
(step 3 below).

## One-time setup

1. **Xcode signed in** with the Apple account of the developer team:
   Xcode → Settings → Accounts. The script signs and uploads with it.
2. **Team ID in `~/.zshrc`** (never in the repo). It is on
   developer.apple.com/account → Membership details:

   ```sh
   export DISTRAVA_TEAM_ID=XXXXXXXXXX
   ```

3. **An App Store Connect record for the app ID**: appstoreconnect.apple.com →
   Apps → + → New App → iOS, name `Distrava` (or e.g. `Distrava Training` if
   taken; only the store name), bundle ID `com.fernandomelo.distrava`, SKU
   `distrava-ios`. Without it the upload stops with "Error Downloading App
   Information" (Xcode's distribution log says `missingApp`).
4. **On the iPhone**: TestFlight installed; after the first upload, App Store
   Connect → the app → TestFlight → Internal Testing → a group with you in it;
   accept the invite on the phone, then TestFlight → Distrava → **Automatic
   Updates** on.

If an upload fails after the archive was built, rerun only the export step the
script printed (`xcodebuild -exportArchive …`); there's no need to rebuild.

### Optional: an App Store Connect API key instead of the Xcode login

Useful for running releases from somewhere without your Apple account (a CI
machine). App Store Connect → Users and Access → Integrations → App Store
Connect API → Team Keys → +, access **Admin** (automatic signing creates
certificates and profiles). Download the `.p8` once to
`~/.appstoreconnect/private_keys/AuthKey_<KEY ID>.p8`, then:

```sh
export ASC_KEY_ID=XXXXXXXXXX
export ASC_ISSUER_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
```

Both or neither: with only one the script stops and says which is missing.

## Which version is on the phone

- The script builds **the branch open in the folder you run it from**. It prints
  the branch and commit before building. Pushing to GitHub changes nothing on
  the phone.
- `dev` is the version on the phone; `main` is the stable one, updated from
  `dev` once it works well there. Each issue gets its own branch, merged into `dev`.
- In the app, More shows the branch, commit, day (UTC) and build number, e.g.
  `dev · 2b8e6c0 · Dec 4`. Builds made before 2026-12-28 don't show it.
- To go back: TestFlight → Distrava → Previous Builds. A build lasts 90 days.

## Each release

In a terminal **outside ai-jail** (Xcode needs the login keychain, your
account and the network), with everything committed:

```sh
cd ~/Desktop/Fernando/strava-copy
git switch dev && git pull                         # the version to put on the phone
.venv/bin/python scripts/release_ios.py            # tests, build, sign, upload
.venv/bin/python scripts/release_ios.py --dry-run  # only print the steps
```

The build number is the UTC time of the build (e.g. `202612011844`), so it
always goes up. Apple processes the upload for 5–30 minutes; then the phone
installs it.

## Why it looks like this

- `build/` is a link to `~/Developer/distrava-build`: inside the
  iCloud-synced Desktop, Apple's code signing rejects the file attributes
  iCloud adds. The script makes the link if it's missing.
- The export-compliance question is answered in the app's Info.plist
  (`ITSAppUsesNonExemptEncryption = false`: only standard HTTPS).
- Team ID and any key stay on your Mac; nothing secret is committed.

## After a new icon or library

An iPhone project that already exists keeps its old icon and libraries until it
is told to refresh them. Run this once, then release as usual:

    .venv/bin/briefcase update iOS -r --update-resources
