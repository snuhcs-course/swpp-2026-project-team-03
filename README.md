# ROCKY

**Final source for review: [`main`](https://github.com/snuhcs-course/swpp-2026-project-team-03/tree/main).**
Clone this branch once to inspect the Android app, native iOS app, shared Kotlin
core, API server and complete music-processing source. You do not need to combine
component branches yourself. `app/my-band` was the app/API branch, not the complete
system. [Source revisions and integration boundaries](docs/SOURCE_INTEGRATION.md).

ROCKY turns a band recording into full-band and instrument practice scores, TAB
and synthesized playback. It transcribes the instruments heard in the recording
and generates requested missing parts. Accounts, a synchronized Library, band
sharing, progress, transposition and measure-based playback support rehearsal.

## Find the implementation

| Path | Role | Entry guide |
| --- | --- | --- |
| `app/` | Android, Jetpack Compose, PDF rendering and playback | [Android](app/README.md) |
| `ios/` | iOS 17+, SwiftUI, PDFKit and AVFoundation | [iOS build and verification](ios/README.md) |
| `shared/` | Kotlin Multiplatform API client, models, domain rules and score timing | [Shared build](shared/build.gradle.kts) |
| `server/` | FastAPI, SQLite accounts/Library, job lifecycle and GPU/CPU Pod orchestration | [Server](server/README.md) |
| `ml/pipeline/` | Unified separation, transcription, arrangement and publication | [Pipeline](ml/pipeline/README.md) |
| `ml/beat_align/`, `experiments/beat-fix/` | Beat/downbeat alignment and beat/bar repairs | [ML source map](ml/README.md) |
| `ml/guitar_tab/` | Lead/rhythm, repeated-phrase correction, bass TAB and playability | [Guitar/bass](ml/guitar_tab/README.md) |
| `ml/midigpt/`, `ml/gp5_to_pdf/` | Missing-part generation adapter and local TAB publication | [Generation](ml/midigpt/README.md) |
| `eval/`, `ml/eval/` | AI evaluation sets, scoring scripts and logs (no audio) | [Evaluation set](eval/README.md), [RWC-P final run](ml/eval/rwc_iter5/README.md) |

```text
Android / iOS -> HTTPS API -> persisted job -> GPU music processing
                                             -> CPU PDF / MP3 publication
                                             -> Library / band sharing
```

## Build and test

```sh
git clone --branch main https://github.com/snuhcs-course/swpp-2026-project-team-03.git
cd swpp-2026-project-team-03

# Android + shared JVM checks (JDK 21, Android SDK 37)
./gradlew :app:assembleDebug :app:testDebugUnitTest :shared:jvmTest

# API checks, without GPU or cluster access (use a separate Python environment)
python -m pip install -r server/requirements-dev.txt
cd server
python -m pytest -q
```

On Windows use `gradlew.bat`. See the [Android guide](app/README.md) for emulator
and server configuration. An APK without local/CI server settings defaults to
`http://localhost:8000` and has no API key; it cannot log in to the hosted service
without the correct build configuration. Keep settings and keys out of Git.

iOS requires macOS, Xcode 16.4, JDK 25 and XcodeGen. Follow the
[iOS guide](ios/README.md) for the shared framework, simulator and signed-device
builds. A simulator artifact is not a signed iPhone release.

Real transcription requires licensed model checkpoints, the separation runtime,
FFmpeg, CUDA resources and score-rendering tools. These are external dependencies,
not bundled app assets. [Pipeline setup](ml/pipeline/README.md) describes the source
layout and deployment mapping. CPU tests and mocked E2E tests do not measure AI
quality or verify a production GPU deployment.

## Evaluation evidence and current limits

- [Requirements and Specifications](https://github.com/snuhcs-course/swpp-2026-project-team-03/wiki/Requirements-and-Specifications)
- [Design Documentation](https://github.com/snuhcs-course/swpp-2026-project-team-03/wiki/Design-Documentation)
- [Testing Documentation](https://github.com/snuhcs-course/swpp-2026-project-team-03/wiki/Testing-Documentation)
- [Release Readiness Report](https://github.com/snuhcs-course/swpp-2026-project-team-03/wiki/Release-Readiness-Report)
- [Integration validation](docs/INTEGRATION_VALIDATION.md)

The evaluated beta was **Android 1.11 (12)** at
`147f06b315523d4a78cd38d38854107b68c9155f`. This source integration also contains
later fixes and the iOS foundation; those changes are not part of the beta
telemetry. The `final-source-2026-12-15` tag is the stable integrated source
snapshot after merge. See [provenance and open follow-ups](docs/SOURCE_INTEGRATION.md).

Scores are practice drafts and may need musical correction. The earlier release
assessment held general release pending stronger first-use and quality evidence.
Model and dataset licenses must be checked before commercial use. This Git
integration changes source organization and documentation; it does not redeploy
the API, replace models, migrate production data or publish a store build.

## Development

Use `main` as the integrated base for new work and open a focused PR. Historical
component and iteration branches preserve earlier work. Existing open feature PRs
retain their bases and are listed in [the source guide](docs/SOURCE_INTEGRATION.md).
Do not commit credentials, local databases, input recordings, reference scores or
generated per-song exports.
