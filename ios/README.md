# ROCKY for iPhone

The iOS target uses SwiftUI, PDFKit, AVFoundation and the shared RockyKit framework.
Use the Android app branch `app/my-band` as the integration base. The repository's
`main` branch currently contains a different project layout.

## Mac build key

The team member building a device app registers the ROCKY API key once in
their Mac login Keychain. Run this in Terminal and enter the key at the hidden
password prompt. Keep `-w` last. Run the same command to update the key.

```sh
security add-generic-password -U -a "$USER" -s com.team3.rocky.build -w
```

Regenerate the Xcode project after pulling this change. Build from a trusted
checkout. The build phase reads this item, writes the key into the app bundle
before signing and fails device builds when the key is missing. End users
only sign in to ROCKY. Key rotation requires rebuilding and distributing the app.
The key can be recovered from a distributed app. Use an app-scoped key and
keep administrative access separate. Never commit or publish a keyed build.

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

The public simulator artifact excludes production credentials. It shows a
test-build notice without a configured server. For a connected simulator,
build locally with the Mac Keychain item above. To inspect the public artifact, extract the artifact and then unzip
`ROCKY-simulator.zip`. With an arm64 simulator already booted run

```sh
xcrun simctl install booted ROCKY.app
xcrun simctl launch booted com.team3.rocky
```

## Server and state

* The public endpoint is `https://team3.swpp-2026-b.snu.ac.kr`. TLS already
  terminates at the course proxy. See [deployment](../server/deploy/README.md).
  No ATS exception, GPU login or new Pod is required.
* All API calls read the same build key, including background refresh and file
  transfer. The installation identifier, session and cached profile use the
  device Keychain. Legacy manually entered keys do not override a new build.
* Server-backed accounts, bands and the library are authoritative on both
  platforms. SQLDelight replaces the local Android band database and provides
  an iOS local store for isolated use. The online band list comes from the API.
  The shared module also holds lineup rules, validation, Korean/English messages,
  Ktor (OkHttp/Darwin), JSON codecs, progress rules and MIDI timing.
* SwiftUI drives the four tabs. Swift uses Ktor for API requests and URLSession for
  email codes, a fallback for failed GETs, disk-backed uploads, downloads and photos. PDF, MIDI and MP3 are cached per
  signed-in user and job when opened. The server records the work ID, so completed
  jobs reach the library even after the app is suspended. Reopen the app to
  refresh progress. Server timestamps limit playback to 24 hours. PDFs and MIDI
  remain available. Measure seeking requires timing and printed positions.
* MP3, WAV and FLAC get a local duration check. OGG validation is delegated to the
  server. Sharing personal scores is disabled. The iOS build does not include the
  Android Crashlytics or usage-event SDK integration or image-based measure inference for legacy PDFs.
* Score files remain inside the app. Only in-app band sharing is exposed.
  Tap the page number to jump, drag it to scrub or swipe between whole pages.
* Allow notifications when starting the first upload. A foreground banner or
  a local notification follows confirmed completion. Background App Refresh
  runs at iOS discretion and can be delayed or disabled. Reopen the app to
  check pending jobs. Completion is never predicted from ETA.

## Remote score alerts (optional)

The default `xcodegen generate` build keeps Personal Team signing and local
notifications. A local alert cannot wake a suspended app to check job status.
To get a system alert from the server while the phone is locked:

1. Register the app's exact bundle ID with Push Notifications on an Apple Developer
   Program team. In `ios/`, run `xcodegen generate --spec project-push.yml`, select
   that team and verify the signed aps-environment entitlement in Xcode.
2. On the API server mount the team's APNs signing key outside the code directory.
   Set `ROCKY_APNS_KEY_FILE` to its path, `ROCKY_APNS_KEY_ID`, `ROCKY_APNS_TEAM_ID`,
   `ROCKY_APNS_TOPIC` (the bundle ID), and `ROCKY_APNS_ENV` (`sandbox` for development
   or `production` for TestFlight/App Store). Use separate deployments for the two
   environments. The ws2 template mounts secret rocky-apns-key at /run/rocky-apns
   and reads these settings from rocky-apns-config. Install both together.
   Never include a .p8 file in the app, Git, CI artifacts or chat.
3. Deploy the updated API and dependencies. Without the key file setting the
   endpoint reports disabled. Sign in, allow alerts on first upload, then start
   a second job and lock the phone. Confirm one notification after completion
   and check the saved score on return. Check Settings → Notifications → ROCKY
   if permission was previously denied. Signing, live APNs and lock-screen
   delivery require a real device test. CI uses a temporary EC key and mock HTTP.


## Verification

```sh
./gradlew :shared:jvmTest :app:testDebugUnitTest :app:lintDebug :app:assembleDebug
./gradlew :shared:iosSimulatorArm64Test :shared:linkDebugFrameworkIosSimulatorArm64
python3 server/deploy/check_mobile_https.py
```

The iOS Gradle tasks require macOS. The optional HTTPS smoke check makes two GET
requests and sends no credentials. The [PR workflow](../.github/workflows/ios.yml)
starts an isolated local FastAPI server and the repository's fake transcription
pipeline. The scheme sets `ROCKY_LOCAL_TEST=1` only for tests.
CI registers a disposable fixture key in the runner’s Keychain for the test
build and requires it on the local server. No production key is used. The integration test
refuses to register or upload unless the endpoint is localhost. This exercises
client I/O and server contracts without running a GPU model.

Before distribution, verify the signed build with real recordings, Bluetooth and
interruption handling, background/resume, expired audio, a second band member and
key changes on the deployed pipeline. Review both language layouts and service
disclosures for the iOS release.

## PR #114 실기기 확인 및 문서 반영

### Android 실기기 검증 결과

커밋 `5399689` 기반의 별도 검증 앱으로 Galaxy S23 Ultra(Android 16)에서 GPU 22 운영 경로를 확인했습니다. 실제 음원 처리 중 홈 화면을 거쳐 복귀한 뒤 작업 한 건이 완료됐고, PDF 악보와 MP3 재생을 확인한 뒤 보관함에서 악보를 다시 열었습니다. Android 13은 에뮬레이터에서만 검증했습니다.

같은 휴대폰에서 로컬 FastAPI와 모의 파이프라인으로 실행한 테스트 57개가 통과했습니다. 아래 운영 환경 검증은 별도로 기록합니다.

### 병합 후 첫 원스토어 빌드 전 확인 권장 항목

다음 항목은 PR 병합을 막지 않습니다. 가능하면 NFR-08 기준인 Android 13 Galaxy에서 GPU 22 운영 경로로 확인합니다.

| 환경 | 확인할 동작 | 기대 결과 |
| --- | --- | --- |
| 느린 모바일 회선 | 전송이 계속되는 상태로 업로드 120초, 다운로드 60초를 각각 넘기기 | 전체 소요 시간만으로 요청이 중단되지 않고 PDF와 MP3가 정상적으로 열림 |
| 프로필 | 테스트 사진을 올린 뒤 다시 로그인해 내려받기 | 변경한 사진이 유지됨 |
| 피드백 | 승인된 테스트 계정으로 별점과 테스트임을 표시한 문제 신고를 전송하고 동의 후 앱 이벤트 확인 | 각 요청이 저장되고 동의 전 이벤트는 전송되지 않음 |
| 두 번째 테스트 폰 | 같은 계정으로 로그인하고 기존 세션 종료를 선택한 뒤 첫 폰에서 계정 정보 새로고침 | 첫 폰이 로그인 화면으로 돌아감 |

결과에는 커밋, 기기와 OS, 측정한 전송 시간, 성공 여부만 남기고 API 키와 사용자 정보는 제외합니다.

### 병합 후 팀 문서 반영안

- **Req & Spec NFR-08** — 기존 Android 13 Galaxy 기준을 유지하고 iOS 17 이상을 별도 검증 대상으로 명시합니다. Apple Silicon 시뮬레이터 결과와 서명된 실기기 결과를 구분합니다.
- **Req & Spec 9장** — iOS 지원 범위 및 위의 플랫폼별 제한을 명시합니다. 서명과 배포는 시뮬레이터 빌드와 분리합니다.
- **Design** — Android Compose와 iOS SwiftUI가 `shared`의 Ktor 클라이언트, JSON 코덱, SQLDelight 로컬 밴드 저장소와 도메인 규칙을 사용합니다. 실제 회원과 밴드 데이터는 서버가 관리합니다. iOS 파일 전송은 URLSession을 사용합니다. Android의 대용량 전송은 소켓 유휴 시간을 제한하고, 일반 API 호출은 전체 요청 시간을 제한합니다.
