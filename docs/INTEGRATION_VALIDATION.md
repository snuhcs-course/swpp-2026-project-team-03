# Source integration validation — 15 December 2026

These checks exercise the **single integrated checkout**, not a combination of
separate working directories. Runtime code was compared against each revision
in [SOURCE_INTEGRATION.md](SOURCE_INTEGRATION.md): no differences were found in
the Python, Kotlin, Swift, JavaScript or runtime configuration files of the
integrated component directories. All five source tips are ancestors of the
integration branch. Entry documentation, ignore rules and CI are updated;
historical per-song exports and IDE metadata are excluded from the working tree.

## Local checks

Environment: Windows, Python 3.14.7 in a fresh task environment, JDK 21 and Android
SDK 37. Python dependencies came from the server/TAB/alpha/keyboard requirement
files, plus SoundFile. Module suites run in separate Python processes to avoid
cross-suite import-name collisions.

| Check | Result |
| --- | --- |
| `./gradlew :app:assembleDebug :app:testDebugUnitTest :shared:jvmTest :app:lintDebug` | **Passed**. Debug APK built; Android 187 tests and shared JVM 8 tests passed; lint reported no issues. |
| `cd server && python -m pytest -q` | **282 passed, 3 skipped**. The three parametrized Pod-script checks require POSIX bash and skip on Windows. The Linux API CI job covers them. |
| `python -m pytest -q ml/beat_align/tests experiments/beat-fix/tests` | **126 passed**. |
| `python -m pytest -q ml/guitar_tab/tests` | **381 passed**. |
| `python -m pytest -q ml/pipeline/tests` | **166 passed**. |
| `python tests/verify_midigpt_prep.py ml/midigpt` | **Passed**. Classification, tempo selection and all five synthetic output parts. |
| `git diff --check` | **Passed**. |

The first Python attempt could not access a pre-existing shared Windows pytest
temporary directory. The successful runs used a fresh task-owned temporary root
and explicit `--basetemp` directories. No application source change was needed.
The first offline Gradle attempt lacked the KMP plugin in cache; the online run
downloaded dependencies and completed successfully.

The pipeline run reports deprecation warnings in the historical joblib artifact
loader under NumPy 2.5. They did not fail the artifact/inference tests. A Starlette
TestClient deprecation warning also appeared; production API code was not changed
as part of this integration.

## Automated checks

- [Android/API workflow](../.github/workflows/android-build.yml): app build, unit
  tests, API tests and emulator E2E against the synthetic pipeline.
- [iOS workflow](../.github/workflows/ios.yml): macOS shared tests, simulator build
  and iPhone simulator E2E against a local synthetic API.
- [Music workflow](../.github/workflows/music-tests.yml): the four CPU music
  checks listed above, on PRs to `main` and pushes to `main`.

Check the integration PR's current Actions runs for remote results. A workflow
definition alone does not establish that a run passed.

## Limits

No GPU inference, production credentials, production database, real recording,
independent classification test set or store deployment was used. Android
instrumented UI tests and iOS builds were not rerun locally in this Windows
session; their workflows provide the separate platform checks. Existing
component evaluation results retain their original source/build scope.
