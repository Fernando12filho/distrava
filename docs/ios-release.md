# Distrava on your iPhone: TestFlight setup and releases

Builds reach the phone through TestFlight internal testing: no App Review,
the TestFlight app installs each new build by itself, and a build lasts 90
days. `scripts/release_ios.py` builds, signs and uploads.

The app ships under the existing App Store Connect record
`com.fernandomelo.distrava` (HealthKit and background delivery already set
up), as version 2.0 so its builds sort after the earlier native 1.0.

## One-time setup

1. **Xcode signed in** with the Apple account of the developer team:
   Xcode → Settings → Accounts. The script signs and uploads with it.
2. **Team ID in `~/.zshrc`** (never in the repo). It is on
   developer.apple.com/account → Membership details:

   ```sh
   export DISTRAVA_TEAM_ID=XXXXXXXXXX
   ```

3. **On the iPhone**: TestFlight installed, you in the app's internal testing
   group, and TestFlight → Distrava → **Automatic Updates** on.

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

## Each release

In a terminal **outside ai-jail** (Xcode needs the login keychain, your
account and the network), with everything committed:

```sh
cd ~/Desktop/Fernando/strava-copy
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
