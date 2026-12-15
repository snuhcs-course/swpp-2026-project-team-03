# ROCKY API server

**Use the repository's `main` branch for the full system.** FastAPI owns accounts,
bands, the synchronized Library, job lifecycle and score delivery. The complete
[processing source](../ml/pipeline/README.md) is in the same checkout.

```text
Android / iOS -> public HTTPS gateway -> reverse tunnel -> CPU API Pod
                                                        -> GPU processing Pod
                                                        -> CPU publication Pod
                                         SQLite + job/run files on shared PVC
```

The configured SGS deployment uses `ROCKY_RUNNER=kubernetes`: the API creates
and watches work Pods with its service account. A laptop agent is an optional
legacy runner, not a requirement of that deployment. The public tunnel is a
separate component. Source manifests are not proof of currently running Pods.

## Local API tests

Use a Python environment separate from the inference runtimes. From the
repository root:

```sh
python -m pip install -r server/requirements-dev.txt
cd server
python -m pytest -q
```

These tests use local fixtures and do not need production keys, accounts, SGS or
GPU inference. The Android/iOS CI workflows use the real API with
`tests/ci_fake_pipeline.py` to test client/server contracts.

## Run locally with the synthetic pipeline

The following POSIX-shell example serves synthetic results for UI development:

```sh
cd server
export ROCKY_RUNNER=subprocess
export ROCKY_HOME="$PWD/.local/app" ROCKY_RUNS="$PWD/.local/runs" ROCKY_INPUTS="$PWD/.local/input"
export ROCKY_MIDI_CMD="python $PWD/tests/ci_fake_pipeline.py midi {audio} {run} {guitar_count}"
export ROCKY_PDF_CMD="python $PWD/tests/ci_fake_pipeline.py pdf {run}"
python -m uvicorn rocky_server.app:app_from_env --factory --host 127.0.0.1 --port 8000
```

This creates local test data and no real transcription. Configure the emulator
or simulator to reach this host. For real inference, supply the installed GPU
runtime and the correct runner paths instead of the fake commands.

## API and state boundaries

| Boundary | Role |
| --- | --- |
| `/auth/*`, `/me/*`, `/bands/*` | User sessions, profile, Library and membership/sharing |
| `POST /jobs`, `GET /jobs/{id}` | Upload, queue/stage/progress and failure/rejection state |
| Job cancel/retry/delete endpoints | Persisted lifecycle with runner cancellation |
| Job result/files endpoints | Completed score manifest and allowed artifacts |
| Job transposition endpoints | Asynchronous/cached key variants |
| Rating, bug report and event endpoints | Feedback and bounded telemetry |

Inspect the [route implementation](rocky_server/app.py) and the local `/docs`
OpenAPI view for request details. `ROCKY_API_KEY`, when configured, requires the
client header in addition to user-session checks. Do not log or commit keys.

SQLite `rocky.db` holds account, session, band, work and telemetry records. The
server saves an authenticated completed job once, even if the phone stops
polling. `auto_saved_jobs` avoids recreating a deleted Library entry. Shared-score
job IDs are resolved from the owner's saved work when needed. Files and job JSON
live on the configured volume. Preserve ownership checks across all clients.

The default synthesized-audio TTL is 86,400 seconds. PDF/MIDI scores remain after
MP3 expiry. Cancellation, abandonment and retention depend on settings and job
ownership; inspect current code/configuration when investigating a result.

## Deployment and operations

[Public HTTPS deployment](deploy/README.md), [four-job configuration](deploy/parallel4.md)
and `k8s/` describe the existing SGS setup. The configured work Pods and always-on
services must fit actual namespace quotas. Review active jobs, PVC space, database
backup and rollback before a deployment. Do not apply an old manifest or delete
an operational Pod as part of source checkout setup.

`ops/` contains health monitoring, log retention, beta extraction and online
SQLite backup utilities. Runtime deployment records and model hashes are separate
from the [integrated source revisions](../docs/SOURCE_INTEGRATION.md).
