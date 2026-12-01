# Distrava on your iPhone: TestFlight setup and releases

Builds reach your phone through TestFlight internal testing: no App Review,
the TestFlight app installs each new build by itself, and a build lasts 90
days. `scripts/release_ios.py` does the building, signing and uploading.

## One-time setup (you)

1. **Join the Apple Developer Program** at developer.apple.com/programs/enroll
   (individual, $99/year). Approval can take up to 48 hours.
2. **Note your Team ID**: developer.apple.com/account → Membership details.
3. **Register the app ID**: developer.apple.com/account → Certificates,
   Identifiers & Profiles → Identifiers → + → App IDs → App.
   - Description: `Distrava`
   - Bundle ID (explicit): `io.github.fernando12filho.distrava`
   - Capabilities: tick **HealthKit** now (needed for MVP step 3; adding it
     later also works).
4. **Create the app record**: appstoreconnect.apple.com → Apps → + → New App.
   - Platform iOS, name `Distrava` (if taken, e.g. `Distrava Training`; only
     the store name, it changes nothing in the app), primary language,
     bundle ID from step 3, SKU e.g. `distrava-ios`, full access.
5. **Create an App Store Connect API key** (lets the script sign and upload
   without your password): App Store Connect → Users and Access →
   Integrations → App Store Connect API → Team Keys → +.
   - Name `distrava-release`, access **Admin** (automatic signing creates
     certificates and profiles, which needs it).
   - Download the `.p8` file (only possible once) and move it to
     `~/.appstoreconnect/private_keys/AuthKey_<KEY ID>.p8`.
   - Note the **Key ID** and the **Issuer ID** shown above the list.
6. **Settings on the Mac**, in `~/.zshrc` (never in the repo):

   ```sh
   export DISTRAVA_TEAM_ID=XXXXXXXXXX
   export ASC_KEY_ID=XXXXXXXXXX
   export ASC_ISSUER_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
   ```

7. **On the iPhone**: install **TestFlight** from the App Store. After the
   first upload, App Store Connect → your app → TestFlight → Internal Testing
   → + group, add yourself; accept the invite on the phone. In TestFlight →
   Distrava, turn on **Automatic Updates**.

## Each release

In a terminal **outside ai-jail** (Xcode needs the login keychain and the
network), with everything committed:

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
- The key file, Team ID and Issuer ID stay on your Mac; nothing secret is
  committed.
