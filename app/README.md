# ROCKY Android

Use the repository's **`main` branch** for the complete application and processing
source. Android uses Compose and the Kotlin Multiplatform [shared core](../shared/).
The native [iOS client](../ios/README.md) is a separate UI over the same API and
common rules.

## Build

Open the repository root in Android Studio. Use JDK 21 and install Android SDK 37.
The Gradle wrapper pins the build tools. `minSdk` is 26; the course device checks
targeted Android 13 and later. Minimum install support is not a claim that every
device has been tested.

```sh
./gradlew :app:assembleDebug :app:testDebugUnitTest :shared:jvmTest
./gradlew :app:lintDebug
./gradlew :app:connectedDebugAndroidTest
```

On Windows use `gradlew.bat`. The last command needs an emulator or a dedicated
test device. Instrumented tests can clear local test data; do not point them at a
personal installation or production account.

## Connect a server

The `rocky.serverUrl` and `rocky.apiKey` Gradle properties (or private root
`local.properties`) configure the build. Without them the APK uses
`http://localhost:8000` and an empty key. Never commit credentials or publish a
privately keyed build as a public test artifact.

For local tests use the [FastAPI server](../server/README.md). An Android emulator
can reach a host server through `http://10.0.2.2:8000`. A USB test device can use
`adb reverse tcp:8000 tcp:8000` and `http://localhost:8000`.

For the hosted service, use the team's configured HTTPS endpoint and app-scoped
key. User login still requires a server account/session. The presence of an app
key does not grant access to another user's scores.

## Main source

| Source | Responsibility |
| --- | --- |
| `src/main/java/com/team3/rocky/RockyApp.kt` | Navigation, Home, upload and Library flows |
| `src/main/java/com/team3/rocky/ResultScreens.kt` | PDF/part viewing, audio, measure seek and transposition |
| `src/main/java/com/team3/rocky/progress/` | Job tracking, cancellation/retry and notifications |
| `src/main/java/com/team3/rocky/auth/`, `band/`, `server/` | Platform integration for account, band and file operations |
| `../shared/src/commonMain/` | Shared client/models, validation, lineup, progress and MIDI timing |

Server-side completion saves authenticated results to the Library. Input
recordings are processed remotely; app builds contain no GPU model weights.
In-app band sharing is supported; external score export is outside the current
implemented product scope.

The [source integration guide](../docs/SOURCE_INTEGRATION.md) identifies the final
beta commit, later changes and still-open feature PRs.
