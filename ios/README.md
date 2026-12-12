# ROCKY for iPhone

The iOS target uses SwiftUI, PDFKit, AVFoundation and the shared RockyKit framework.
Use the Android app branch `app/my-band` as the integration base. The repository's
`main` branch currently contains a different project layout.

## Run on an Apple Silicon Mac

Use Xcode 16.4 with an installed iOS simulator, JDK 25 and XcodeGen. The deployment
target is iOS 17. From the repository root run

```sh
brew install xcodegen
chmod +x gradlew
cd ios
xcodegen generate
open ROCKY.xcodeproj
```

Choose the ROCKY scheme and an arm64 iPhone simulator. The build phase calls
`embedAndSignAppleFrameworkForXcode`. If Xcode cannot find Java, make the JDK
available to GUI apps. Regenerate the project after adding files. For a physical
iPhone choose your Apple signing team and an available bundle identifier in Xcode.
The simulator artifact from Actions cannot be installed on a phone.

For the downloadable build, extract the artifact and then unzip
`ROCKY-simulator.zip`. With an arm64 simulator already booted run

```sh
xcrun simctl install booted ROCKY.app
xcrun simctl launch booted com.team3.rocky
```

## Server and state

* The public endpoint is `https://team3.swpp-2026-b.snu.ac.kr`. TLS already
  terminates at the course proxy. See [deployment](../server/deploy/README.md).
  No ATS exception, GPU login, new Pod or server key is required to build.
* Enter the team's ROCKY API key on the sign-in screen and check the connection.
  The health route is public, while the options route requires the key on the
  current server. Do not check in credentials. The key, installation identifier,
  session and cached profile are stored in this device's Keychain.
* Server-backed accounts, bands and the library are authoritative on both
  platforms. SQLDelight replaces the local Android band database and provides
  an iOS local store for isolated use. The online band list comes from the API.
  The shared module also holds lineup rules, validation, Korean/English messages,
  Ktor (OkHttp/Darwin), JSON codecs, progress rules and MIDI timing.
* SwiftUI drives the four tabs. Swift uses Ktor for API requests and URLSession for
  disk-backed uploads, downloads and photos. PDF, MIDI and MP3 are cached per
  signed-in user and job when opened. The server records the work ID, so completed
  jobs reach the library even after the app is suspended. Reopen the app to
  refresh progress. Server timestamps limit playback to 24 hours. PDFs and MIDI
  remain available. Measure seeking requires timing and printed positions.
* MP3, WAV and FLAC get a local duration check. OGG validation is delegated to the
  server. Sharing personal scores is disabled. The iOS build does not include the
  Android Crashlytics or usage-event SDK integration, Android background
  notifications or image-based measure inference for legacy PDFs.

## Verification

```sh
./gradlew :shared:jvmTest :app:testDebugUnitTest :app:lintDebug :app:assembleDebug
./gradlew :shared:iosSimulatorArm64Test :shared:linkDebugFrameworkIosSimulatorArm64
python3 server/deploy/check_mobile_https.py
```

The iOS Gradle tasks require macOS. The optional HTTPS smoke check makes two GET
requests and sends no credentials. The [PR workflow](../.github/workflows/ios.yml)
starts an isolated local FastAPI server and the repository's fake transcription
pipeline. The scheme sets `ROCKY_LOCAL_TEST=1` only for tests. The integration test
refuses to register or upload unless the endpoint is localhost. This exercises
client I/O and server contracts without running a GPU model.

Before distribution, verify the signed build with real recordings, Bluetooth and
interruption handling, background/resume, expired audio, a second band member and
key changes on the deployed pipeline. Review both language layouts and service
disclosures for the iOS release.
