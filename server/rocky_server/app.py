"""ROCKY HTTP API for the Android app.

POST /jobs                upload a song and the instruments to play -> job id
                          (with "Authorization: Bearer <token>" the job records who uploaded it)
GET  /jobs/{id}           state and progress (stage, chunks, percent, time left)
POST /jobs/{id}/cancel    stop a queued or active job
GET  /jobs/{id}/result    PDF and MIDI files of a finished job
GET  /jobs/{id}/files/... download one of those files
DELETE /jobs/{id}         delete the job and its files (a running job is cancelled first)
GET  /health              liveness check

Members and bands (SQLite at ROCKY_HOME/rocky.db; see accounts.py). Login returns a token
that later calls send as "Authorization: Bearer <token>":
POST /auth/signup, POST /auth/login, POST /auth/logout, GET /auth/taken?email=|nickname=
GET  /auth/options        whether sign-up needs an emailed code and password reset works (SMTP set)
POST /auth/email-code     email a 6-digit code: {"email", "purpose": "signup" | "reset"}
POST /auth/email-code/verify  check a code without using it up (the app's ✓ before the last step)
POST /auth/password-reset {"email", "code", "password"}: new password, every phone logged out
  (signup and login take "device"; login is 409 field "session" (a warning) while another phone is
   logged in, and "force": true logs in anyway and logs the other phone out)
GET|PATCH /me             my profile (nickname, instruments)
GET/POST /me/folders      private folder list with work_ids, or create a folder by name
PATCH/DELETE /me/folders/{folder_id}  rename or unfile its scores and remove the folder
PUT /me/folder-items      move work_ids together to folder_id (null to unfile)
GET  /me/works            my library (보관함), the same on every phone
POST /me/delete           회원 탈퇴 (password in the body); the member's songs go unless a band uses them
PUT  /me/settings         My info dark mode / language, so another phone shows the same (GET /me returns them)
POST /bug-reports         report a problem with the app (login optional); GET /bug-reports lists them
POST /events              app events in batches (beta plan I5, login optional): {"events": [{"name",
                          "at", "job_id", "props"}], "app_version", "device", "os"}; see telemetry.py
Every request is also timed into the request_log table (beta plan I8; route template, status, ms).
PUT  /me/works/{work_id}  save a score to my library (403 for a song another member uploaded);
                          DELETE /me/works/{work_id}  remove it
PATCH /me/works/{work_id}  rename my score in my library and every band I shared it to
GET  /me/works/{work_id}/shared  whether I shared that score to a band
GET|POST /bands           my bands / make a band;  POST /bands/join  join with an invite code
GET|PATCH /bands/{id}     band detail / rename (owner);  POST /bands/{id}/leave
POST /bands/{id}/scores   share a score;  PATCH /bands/{id}/scores/{sid}  rename it

Settings (environment variables):
  ROCKY_RUNNER      agent (SGS: a laptop agent creates the Pods), kubernetes (the API pod
                    creates them; needs RBAC) or subprocess (run the commands here)
  ROCKY_HOME        where job records live (default /data/rocky-unified/app)
  ROCKY_RUNS        where unified.py writes each job (default /data/rocky-unified/runs)
  ROCKY_INPUTS      where uploads are saved (default /data/input/app)
  ROCKY_API_KEY     if set, every request needs header X-Rocky-Key with this value
  ROCKY_MAX_UPLOAD_MB  upload size limit (default 60)
  ROCKY_PARALLEL    songs processed at once = GPUs usable at once (default 1)
  ROCKY_MIDI_CPU, ROCKY_MIDI_MEMORY  limits of each GPU Pod (default 4 and 16Gi)
  ROCKY_MIDI_THREADS  if set, OMP_NUM_THREADS/OPENBLAS_NUM_THREADS of each GPU Pod (default unset)
  ROCKY_PDF_CPU, ROCKY_PDF_MEMORY  limits of each PDF and key-change Pod (default 4 and 8Gi)
  ROCKY_SESSION_IDLE_DAYS  a phone unused this long no longer blocks a login elsewhere (default 14)
  ROCKY_AUDIO_TTL_SEC  listening MP3s are served and kept this long after a song finishes
                    (default 86400 = 24 h, 0 keeps them); PDF and MIDI are kept
  ROCKY_SMTP_HOST, ROCKY_SMTP_PORT, ROCKY_SMTP_USER, ROCKY_SMTP_PASSWORD, ROCKY_SMTP_FROM,
  ROCKY_EMAIL_VERIFY  emailed codes for sign-up and password reset (see mailer.py; unset = no mail)
  ROCKY_REQUEST_LOG  0 turns off the request_log timing rows (default on)
"""

from __future__ import annotations

import logging
import json
import os
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from .accounts import AccountError, Accounts, User
from .jobs import JobStore, RetryRefused, Worker, audio_expired, audio_expires_at, without_audio
from .mailer import MailError, Mailer, code_mail, email_verification_from_env, mailer_from_env
from .lineup import APP_PARTS, LineupError, pipeline_args
from .progress import allowed_paths, result_files, run_progress
from .rating_model import model_assignment, rating_model
from .runners import guitar_count_option, make_runner
from .telemetry import MAX_EVENTS, RequestLog, clean_event, route_of, text

INSTRUMENTS = ("piano", "guitar", "bass", "drums")
AUDIO_EXT = (".wav", ".mp3", ".flac", ".m4a", ".ogg")
CHUNK = 1024 * 1024


MODES = ("band", "personal")


def job_stage_times(job, run: Path) -> dict | None:
    try:
        stages = json.loads((run / "manifest.json").read_text(encoding="utf-8")).get("stage_times")
    except (OSError, ValueError, AttributeError):
        stages = None
    stages = dict(stages) if isinstance(stages, dict) else {}
    if job.publish_started_at is not None:
        stages["publish_scores"] = {
            "started_at": job.publish_started_at, "finished_at": job.publish_finished_at,
            "status": ("running" if job.publish_finished_at is None else
                       "cancelled" if job.state in ("cancelling", "cancelled") else
                       "failed" if job.state == "failed" else "complete"),
        }
    return stages or None


KST = timezone(timedelta(hours=9))
SCORE_ORDER = ("piano", "drums", "bass", "guitar", "guitar2")


def library_entry(job, run: Path) -> dict:
    """The library entry the app saves for a finished song (ScoreJob.toWork), worked out on the server.
    The app saves the same entry when it is still open; its own save then replaces this one."""
    try:  # the same manifest fields that GET /jobs/{id}/result gives the app
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        result = {"original_parts": manifest.get("original_parts"), "generated_parts": manifest.get("generated_targets"),
                  "guitars_delivered": manifest.get("guitars_delivered"), "faint_parts": manifest.get("faint_parts")}
    except (OSError, ValueError, AttributeError):  # no readable manifest: save what the upload said
        result = {}
    lineup = [p for p in job.lineup if p in APP_PARTS] or list(job.requested)
    generated = result.get("generated_parts") or []
    one_guitar = result.get("guitars_delivered") == 1 and "guitar2" in lineup
    instruments = [p for p in lineup if not (one_guitar and p == "guitar2")]
    claimed = list(job.original)
    faint = set()
    if claimed:  # Demo.faintParts
        faint = {p for p in result.get("faint_parts") or [] if p in INSTRUMENTS}
        if "guitar" in faint and "guitar2" in lineup and "guitar2" in claimed:
            faint.add("guitar2")
        faint = {p for p in faint if p in lineup and p in claimed}
    faint = {p for p in faint if p not in generated}
    original = {p for p in result.get("original_parts") or [] if p in INSTRUMENTS}  # originalFromServer
    if "guitar" in original and "guitar2" in lineup and "guitar" not in generated:
        original.add("guitar2")
    order = lambda parts: [p for p in SCORE_ORDER if p in parts]
    return {"job_id": job.id, "title": job.title, "instruments": instruments,
            "date": datetime.fromtimestamp(job.work_id / 1000, KST).strftime("%Y.%m.%d %H:%M"),
            "original": order(original | faint), "unrecognized": order(faint),
            "personal": job.mode == "personal"}


def create_app(store: JobStore | None = None, runner=None, start_worker: bool = True,
               accounts: Accounts | None = None, mailer: Mailer | None = None) -> FastAPI:
    guitar_count_option()  # fail at startup for a mistyped classifier setting
    store = store or JobStore(Path(os.environ.get("ROCKY_HOME", "/data/rocky-unified/app")),
                              Path(os.environ.get("ROCKY_RUNS", "/data/rocky-unified/runs")),
                              Path(os.environ.get("ROCKY_INPUTS", "/data/input/app")))
    runner = runner or make_runner(os.environ.get("ROCKY_RUNNER", "kubernetes"))
    accounts = accounts or Accounts(store.root / "rocky.db")
    if mailer is not None:  # passed in by app_from_env (SMTP settings) or a test
        accounts.email_verification = email_verification_from_env(mailer)
    def saved(job) -> None:
        accounts.record_experiment_job(
            job, model_assignment(store.run_dir(job.id)), job_stage_times(job, store.run_dir(job.id)))
        if job.state == "complete" and job.user_id is not None and job.work_id is not None:
            accounts.auto_save_work(job.user_id, job.work_id, library_entry(job, store.run_dir(job.id)))
    store.on_save = saved
    def purged(job_id: str) -> None:
        accounts.delete_experiment_job(job_id)
        accounts.forget_job(job_id)  # no phone can open it any more
    store.on_purge = purged
    for existing in store.all():
        if store.is_deleted(existing.id):  # Worker.start purges deleted songs and their rows
            continue
        try:
            accounts.record_experiment_job(existing, model_assignment(store.run_dir(existing.id)),
                                           job_stage_times(existing, store.run_dir(existing.id)))
        except Exception:  # analysis records must not keep the API from starting
            logging.exception("Could not record experiment state for job %s", existing.id)
    worker = Worker(store, runner, int(os.environ.get("ROCKY_PARALLEL", "1")))
    api_key = os.environ.get("ROCKY_API_KEY", "")
    max_bytes = int(os.environ.get("ROCKY_MAX_UPLOAD_MB", "60")) * CHUNK
    transpose_guard = threading.Lock()
    transpose_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rocky-transpose")
    transpose_tasks: dict[tuple[str, int], Future] = {}
    transpose_job_locks: dict[str, threading.Lock] = {}
    request_log = (RequestLog(accounts.save_request_times)
                   if os.environ.get("ROCKY_REQUEST_LOG", "1") != "0" else None)

    @asynccontextmanager
    async def lifespan(_app):
        if start_worker:
            worker.start()
        if request_log is not None:
            request_log.start()
        try:
            yield
        finally:
            if request_log is not None:
                request_log.stop()  # write what is still waiting

    app = FastAPI(title="ROCKY API", version="1.0", lifespan=lifespan)
    app.state.store, app.state.worker, app.state.accounts = store, worker, accounts
    app.state.request_log = request_log

    if request_log is not None:
        @app.middleware("http")
        async def time_requests(request: Request, call_next):
            started, status = time.perf_counter(), 500
            try:
                response = await call_next(request)
                status = response.status_code
                return response
            finally:
                # time until the response starts (headers); a file download keeps streaming after this
                request_log.add(int(time.time() * 1000), request.method, route_of(request), status,
                                (time.perf_counter() - started) * 1000)

    @app.exception_handler(AccountError)
    async def account_error(_request, exc: AccountError):
        return JSONResponse({"detail": exc.message, "field": exc.field}, status_code=exc.status)

    def check_key(x_rocky_key: str | None = Header(default=None)) -> None:
        if api_key and x_rocky_key != api_key:
            raise HTTPException(401, "missing or wrong X-Rocky-Key")

    def current_user(authorization: str | None = Header(default=None)) -> User:
        token = (authorization or "").removeprefix("Bearer ").strip()
        user = accounts.user_for_token(token) if token else None
        if user is None:
            raise HTTPException(401, "login required")
        return user

    def optional_user(authorization: str | None = Header(default=None)) -> User | None:
        """The member who sent the request, or None (no token, or a token that is no longer valid).
        Uploads still work without a login; the job is then stored without an owner."""
        token = (authorization or "").removeprefix("Bearer ").strip()
        return accounts.user_for_token(token) if token else None

    def find(job_id: str):
        job = store.get(job_id) if re.fullmatch(r"[0-9a-f]{12}", job_id) else None
        if job is None or store.is_deleted(job_id):
            raise HTTPException(404, "no such job")
        return job

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.post("/jobs", status_code=201, dependencies=[Depends(check_key)])
    async def create_job(file: UploadFile = File(...), requested: str = Form(""),
                         title: str = Form(""), original: str = Form(""), lineup: str = Form(""),
                         mode: str = Form("band"), work_id: str = Form(""),
                         user: User | None = Depends(optional_user)) -> dict:
        parts = [p.strip() for p in requested.split(",") if p.strip()]
        if len(parts) != len(set(parts)) or any(p not in INSTRUMENTS for p in parts):
            raise HTTPException(422, f"requested must be distinct names from {','.join(INSTRUMENTS)}")
        # lineup: our band in app part names (guitar2 = second guitar); falls back to `requested`.
        # original: what the user heard in the song, same names; empty = "I don't know".
        app_lineup = [p.strip() for p in lineup.split(",") if p.strip() in APP_PARTS] or parts
        orig = [p.strip() for p in original.split(",") if p.strip() in APP_PARTS]
        # mode: "band" (every part of the band) or "personal" (solo practice: one kind of instrument,
        # guitar may be one or two). Old apps send nothing, which is band.
        mode = mode.strip() or "band"
        if mode not in MODES:
            raise HTTPException(422, f"mode must be one of {','.join(MODES)}")
        if mode == "personal" and len({"guitar" if p == "guitar2" else p for p in app_lineup}) != 1:
            raise HTTPException(422, "personal practice takes exactly one kind of instrument (up to two guitars)")
        try:
            pipe_original, pipe_requested = pipeline_args(app_lineup, orig)
        except LineupError as exc:
            raise HTTPException(422, str(exc)) from exc
        ext = Path(file.filename or "").suffix.lower()
        if ext not in AUDIO_EXT:
            raise HTTPException(415, f"audio must be one of {' '.join(AUDIO_EXT)}")
        job = store.create(title.strip()[:120] or Path(file.filename or "song").stem, "", parts,
                           original=orig, lineup=app_lineup,
                           pipeline_original=pipe_original, pipeline_requested=pipe_requested, mode=mode,
                           user_id=user.id if user else None,
                           work_id=int(work_id) if user and re.fullmatch(r"[0-9]{1,18}", work_id.strip()) else None)
        target = store.inputs / f"{job.id}{ext}"
        size = 0
        with target.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    out.close()
                    store.purge(job.id)
                    raise HTTPException(413, f"file is larger than {max_bytes // CHUNK} MB")
                out.write(chunk)
        if size == 0:
            store.purge(job.id)
            raise HTTPException(422, "empty file")
        store.update(job, filename=target.name, state="queued")
        if store.is_deleted(job.id):  # deleted while the file was still arriving
            store.purge(job.id)
            raise HTTPException(410, "job was deleted during upload")
        worker.seen(job.id)
        worker.notify()
        return {"id": job.id, "state": job.state}

    @app.get("/jobs/{job_id}", dependencies=[Depends(check_key)])
    def job_status(job_id: str) -> dict:
        job = find(job_id)
        if job.state in ("queued", "running", "publishing"):
            worker.seen(job.id)  # the app is still waiting for this song
        body = {"id": job.id, "title": job.title, "requested": job.requested, "state": job.state,
                "queue_position": worker.queue_position(job.id), "error": job.error, "note": job.note,
                "reason": job.reason, "error_code": job.error_code, "message": job.user_message,
                "retryable": job.retryable, "retry_after_sec": job.retry_after_sec,
                "retry_from": job.retry_from, "mode": job.mode}
        if job.state == "queued":
            body.update(stage="SEPARATE", completed=0, total=1, fraction=0.0, eta_sec=None)
        elif job.state == "complete":
            body.update(stage="ARRANGE", completed=1, total=1, fraction=1.0, eta_sec=0)
        else:
            elapsed = time.time() - job.started_at if job.started_at else None
            body.update(run_progress(store.run_dir(job.id), elapsed))
        return body

    @app.post("/jobs/{job_id}/retry", dependencies=[Depends(check_key)])
    def retry_job(job_id: str) -> dict:
        """Run a failed song again under the same id. A run with full_score.mid only runs the
        PDF stage again; otherwise unified.py --resume skips the stages that already finished."""
        find(job_id)
        try:
            return worker.retry(job_id)
        except RetryRefused as refused:
            raise HTTPException(refused.status, refused.detail)

    @app.post("/jobs/{job_id}/cancel", dependencies=[Depends(check_key)])
    def cancel_job(job_id: str) -> dict:
        find(job_id)
        try:
            state = worker.cancel(job_id)
        except NotImplementedError as exc:
            raise HTTPException(501, str(exc)) from exc
        return {"id": job_id, "state": state}

    @app.delete("/jobs/{job_id}", dependencies=[Depends(check_key)])
    def delete_job(job_id: str) -> dict:
        find(job_id)
        if accounts.job_shared(job_id):  # band members still open it from here
            raise HTTPException(409, "the score is shared to a band")
        with transpose_guard:
            if any(key[0] == job_id and not task.done() for key, task in transpose_tasks.items()):
                raise HTTPException(409, "key change is still processing")
            outcome = worker.delete(job_id)
        if outcome is None:
            raise HTTPException(404, "no such job")
        return {"id": job_id, "deleted": outcome == "deleted", "pending": outcome == "pending"}

    # ---- star ratings (app: the stars under the last score page) ----
    @app.put("/jobs/{job_id}/rating", dependencies=[Depends(check_key)])
    def rate_job(job_id: str, body: dict = Body(...), authorization: str | None = Header(default=None)) -> dict:
        job = find(job_id)
        token = (authorization or "").removeprefix("Bearer ").strip()
        rater = accounts.user_for_token(token) if token else None
        model = rating_model(store.run_dir(job_id)) if job.state == "complete" else None
        return accounts.rate(job_id, body.get("stars"), rater, str(body.get("title", "")), body.get("instruments") or [],
                             body.get("comment"), model=model)

    @app.get("/ratings", dependencies=[Depends(check_key)])
    def all_ratings() -> dict:
        return accounts.ratings()

    # ---- problem reports (app: score ⋮ menu and My info; beta plan I10) ----
    @app.post("/bug-reports", status_code=201, dependencies=[Depends(check_key)])
    def report_bug(body: dict = Body(...), user: User | None = Depends(optional_user)) -> dict:
        return accounts.report_bug(user, body)

    @app.post("/events", dependencies=[Depends(check_key)])
    def app_events(body: dict = Body(...), user: User | None = Depends(optional_user)) -> dict:
        events = body.get("events")
        if not isinstance(events, list):
            raise HTTPException(422, "events must be a list")
        if len(events) > MAX_EVENTS:
            raise HTTPException(413, f"at most {MAX_EVENTS} events at once")
        now = int(time.time() * 1000)
        rows = [r for r in (clean_event(e, now) for e in events) if r is not None]
        accounts.save_events(user, rows, text(body, "app_version", 40), text(body, "device", 80),
                             text(body, "os", 40))
        # skipped: unknown event names; the app keeps nothing to resend for them
        return {"saved": len(rows), "skipped": len(events) - len(rows)}

    @app.get("/bug-reports", dependencies=[Depends(check_key)])
    def all_bug_reports() -> dict:
        return {"items": accounts.bug_reports()}

    @app.get("/jobs/{job_id}/result", dependencies=[Depends(check_key)])
    def job_result(job_id: str) -> dict:
        job = find(job_id)
        if job.state != "complete":
            raise HTTPException(409, f"job is {job.state}")
        return {"id": job.id, "title": job.title, "mode": job.mode, **song_result(job, store.run_dir(job.id))}

    def song_result(job, run: Path) -> dict:
        """Result files of the song (or one of its keys). MP3s are listed for a day after the song
        finished; `audio_expires_at` tells the app when to hide its player."""
        result = result_files(run)
        if audio_expired(job):
            without_audio(result)
        result["audio_expires_at"] = audio_expires_at(job)
        return result

    @app.get("/jobs/{job_id}/files/{rel:path}", dependencies=[Depends(check_key)])
    def job_file(job_id: str, rel: str):
        job = find(job_id)
        if job.state != "complete":
            raise HTTPException(409, f"job is {job.state}")
        run = store.run_dir(job.id)
        # Only files listed in the result can be downloaded (no other paths on the volume).
        if rel not in allowed_paths(song_result(job, run)):
            raise HTTPException(404, "not a result file")
        media = {"pdf": "application/pdf", "mp3": "audio/mpeg", "json": "application/json"}.get(
            rel.rsplit(".", 1)[-1], "audio/midi")
        return FileResponse(run / rel, media_type=media, filename=Path(rel).name)

    def transposed_run(job_id: str, semitones: int) -> Path:
        if not -12 <= semitones <= 12:
            raise HTTPException(422, "semitones must be between -12 and 12")
        job = find(job_id)
        if job.state != "complete":
            raise HTTPException(409, f"job is {job.state}")
        return store.run_dir(job.id) if semitones == 0 else store.run_dir(job.id) / "transpositions" / f"{semitones:+d}"

    def transposed_result(job_id: str, semitones: int) -> dict:
        run = transposed_run(job_id, semitones)
        try:
            result = song_result(find(job_id), run)
            paths = allowed_paths(result)
            if any(Path(path).is_absolute() or ".." in Path(path).parts for path in paths):
                raise ValueError("invalid result path")
            if not all((run / path).is_file() for path in paths):
                raise FileNotFoundError("transposition is incomplete")
        except (OSError, ValueError, KeyError, TypeError):
            raise HTTPException(404, "transposed score is not ready") from None
        return {"id": job_id, "title": find(job_id).title, "semitones": semitones, **result}

    def render_transposition(job_id: str, semitones: int, run: Path) -> None:
        # Different songs can render concurrently; variants of one song cannot
        # race over its source files or consume multiple publication Pods.
        with transpose_job_locks[job_id]:
            try:
                transposed_result(job_id, semitones)
                return
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
            runner.run_transpose(f"{job_id}-{abs(semitones):02d}{'p' if semitones > 0 else 'm'}",
                                 store.run_dir(job_id), run, semitones, store.log(job_id))
            transposed_result(job_id, semitones)

    @app.post("/jobs/{job_id}/transpositions/{semitones}", dependencies=[Depends(check_key)])
    def make_transposition(job_id: str, semitones: int, response: Response) -> dict:
        run = transposed_run(job_id, semitones)
        if semitones == 0:
            return transposed_result(job_id, semitones)
        try:
            return transposed_result(job_id, semitones)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        if not callable(getattr(runner, "run_transpose", None)):
            raise HTTPException(501, "transposition is not supported by this runner")
        key = (job_id, semitones)
        with transpose_guard:
            if store.get(job_id) is None:
                raise HTTPException(404, "no such job")
            try:
                return transposed_result(job_id, semitones)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
            future = transpose_tasks.get(key)
            if future is None or future.done():
                transpose_job_locks.setdefault(job_id, threading.Lock())
                future = transpose_pool.submit(render_transposition, job_id, semitones, run)
                transpose_tasks[key] = future
        response.status_code = 202
        return {"id": job_id, "semitones": semitones,
                "state": "running" if future.running() else "queued"}

    @app.get("/jobs/{job_id}/transpositions/{semitones}", dependencies=[Depends(check_key)])
    def transposition_status(job_id: str, semitones: int) -> dict:
        transposed_run(job_id, semitones)
        try:
            return {"state": "complete", **transposed_result(job_id, semitones)}
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        with transpose_guard:
            future = transpose_tasks.get((job_id, semitones))
        if future is None:
            raise HTTPException(404, "transposition was not requested")
        if future.done():
            error = future.exception()
            if error is not None:
                return {"id": job_id, "semitones": semitones, "state": "failed",
                        "error": str(error)[:300]}
            return {"id": job_id, "semitones": semitones, "state": "failed",
                    "error": "transposed score is incomplete"}
        return {"id": job_id, "semitones": semitones,
                "state": "running" if future.running() else "queued"}

    @app.get("/jobs/{job_id}/transpositions/{semitones}/result", dependencies=[Depends(check_key)])
    def get_transposition(job_id: str, semitones: int) -> dict:
        return transposed_result(job_id, semitones)

    @app.get("/jobs/{job_id}/transpositions/{semitones}/files/{rel:path}", dependencies=[Depends(check_key)])
    def transposed_file(job_id: str, semitones: int, rel: str):
        run = transposed_run(job_id, semitones)
        result = transposed_result(job_id, semitones)
        if rel not in allowed_paths(result):
            raise HTTPException(404, "not a result file")
        media = {"pdf": "application/pdf", "mp3": "audio/mpeg", "json": "application/json"}.get(
            rel.rsplit(".", 1)[-1], "audio/midi")
        return FileResponse(run / rel, media_type=media, filename=Path(rel).name)

    # ---- members ----
    keyed = [Depends(check_key)]

    def session(user: User, token: str) -> dict:
        return {"token": token, "user": user.json()}

    @app.post("/auth/signup", status_code=201, dependencies=keyed)
    def sign_up(body: dict = Body(...)) -> dict:
        user, token = accounts.sign_up(str(body.get("email", "")), str(body.get("password", "")),
                                       str(body.get("nickname", "")), body.get("instruments") or [],
                                       str(body.get("device", ""))[:200], str(body.get("code", ""))[:20])
        return session(user, token)

    @app.get("/auth/options", dependencies=keyed)
    def auth_options() -> dict:
        return {"email_verification": accounts.email_verification, "password_reset": mailer is not None}

    @app.post("/auth/email-code", dependencies=keyed)
    def email_code(body: dict = Body(...)) -> dict:
        if mailer is None:
            raise AccountError(503, "지금은 인증 메일을 보낼 수 없어요", "email")
        email, purpose = str(body.get("email", ""))[:300], str(body.get("purpose", "signup"))
        code = accounts.new_email_code(email, purpose)
        to = email.strip().lower()
        if purpose == "reset":
            # Sent after answering, so the answer takes the same time whether or not the address has an
            # account (an unknown address gets no mail). A failed send is only logged.
            if code is not None:
                threading.Thread(target=send_quietly, args=(to, purpose, code), daemon=True,
                                 name="rocky-reset-mail").start()
        elif code is not None:
            subject, text = code_mail(purpose, code)
            try:
                mailer.send(to, subject, text)
            except MailError:
                accounts.forget_email_code(email, purpose)
                raise AccountError(502, "인증 메일을 보내지 못했어요. 잠시 후 다시 해 주세요", "email")
        return {"sent": True, "expires_in": 600, "resend_after": 60}

    def send_quietly(to: str, purpose: str, code: str) -> None:
        subject, text = code_mail(purpose, code)
        try:
            mailer.send(to, subject, text)
        except MailError:
            logging.warning("Could not send a password reset code")

    @app.post("/auth/email-code/verify", dependencies=keyed)
    def email_code_verify(body: dict = Body(...)) -> dict:
        accounts.check_email_code(str(body.get("email", ""))[:300], str(body.get("purpose", "signup")),
                                  str(body.get("code", ""))[:20])
        return {"ok": True}

    @app.post("/auth/password-reset", dependencies=keyed)
    def password_reset(body: dict = Body(...)) -> dict:
        if mailer is None:
            raise AccountError(503, "지금은 비밀번호를 다시 정할 수 없어요", "email")
        accounts.reset_password(str(body.get("email", ""))[:300], str(body.get("code", ""))[:20],
                                str(body.get("password", "")))
        return {"ok": True}

    @app.post("/auth/login", dependencies=keyed)
    def login(body: dict = Body(...)) -> dict:
        found = accounts.login(str(body.get("email", "")), str(body.get("password", "")),
                               str(body.get("device", ""))[:200], body.get("force") is True)
        if found is None:  # same answer for an unknown email and a wrong password
            raise HTTPException(401, "wrong email or password")
        return session(*found)

    @app.post("/auth/logout", dependencies=keyed)
    def logout(authorization: str | None = Header(default=None)) -> dict:
        token = (authorization or "").removeprefix("Bearer ").strip()
        if token:
            accounts.logout(token)
        return {"ok": True}

    @app.get("/auth/taken", dependencies=keyed)
    def taken(email: str = "", nickname: str = "", authorization: str | None = Header(default=None)) -> dict:
        if email:
            return {"taken": accounts.email_taken(email)}
        token = (authorization or "").removeprefix("Bearer ").strip()
        me = accounts.user_for_token(token) if token else None
        return {"taken": accounts.nickname_taken(nickname, me.id if me else None)}

    @app.get("/me", dependencies=keyed)
    def me(user: User = Depends(current_user)) -> dict:
        # photo_at and settings let a phone that just logged in show the same My info as the other phone
        return {**user.json(), "photo_at": accounts.photo_at(user.id), "settings": accounts.settings(user.id)}

    @app.post("/me/delete", dependencies=keyed)
    def delete_me(body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        """회원 탈퇴 (password required). The member's own songs go with the account unless a band still
        uses them; songs still being made are cancelled. See Accounts.delete_account for what stays."""
        accounts.check_password(user, body.get("password"))
        mine = accounts.owned_jobs(user) | {j.id for j in store.all() if j.user_id == user.id}
        accounts.delete_account(user)
        photo_file(user.id).unlink(missing_ok=True)
        deleted, kept = 0, 0
        for job_id in sorted(mine):
            job = store.get(job_id)
            if job is None:
                continue
            if accounts.job_shared(job_id):
                store.update(job, user_id=None)  # stays for the band, no longer tied to the account
                kept += 1
                continue
            with transpose_guard:
                outcome = worker.delete(job_id)
            deleted += outcome is not None
        return {"deleted": True, "songs_deleted": deleted, "songs_kept_for_bands": kept}

    @app.put("/me/settings", dependencies=keyed)
    def put_settings(body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        return accounts.save_settings(user, body)

    @app.patch("/me", dependencies=keyed)
    def update_me(body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        return accounts.update_profile(user, str(body.get("nickname", "")), body.get("instruments") or []).json()

    # ---- profile photos: band members see each other's photo ----
    photo_dir = store.root / "photos"
    PHOTO_MAX = 2 * 1024 * 1024

    def photo_file(user_id: int) -> Path:
        return photo_dir / f"{user_id}.jpg"

    @app.put("/me/photo", dependencies=keyed)
    async def put_photo(request: Request, user: User = Depends(current_user)) -> dict:
        data = await request.body()
        if len(data) > PHOTO_MAX:
            raise HTTPException(413, "photo is larger than 2 MB")
        if not (data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG")):
            raise HTTPException(415, "send a JPEG or PNG image")
        photo_dir.mkdir(parents=True, exist_ok=True)
        tmp = photo_file(user.id).with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(photo_file(user.id))
        return {"photo_at": accounts.set_photo(user, True)}

    @app.delete("/me/photo", dependencies=keyed)
    def delete_photo(user: User = Depends(current_user)) -> dict:
        photo_file(user.id).unlink(missing_ok=True)
        accounts.set_photo(user, False)
        return {"photo_at": None}

    @app.get("/users/{user_id}/photo", dependencies=keyed)
    def get_photo(user_id: int, user: User = Depends(current_user)) -> FileResponse:
        f = photo_file(user_id)
        if accounts.photo_at(user_id) is None or not f.is_file():
            raise HTTPException(404, "no photo")
        return FileResponse(f, media_type="image/jpeg")

    @app.get("/me/works", dependencies=keyed)
    def my_works(user: User = Depends(current_user)) -> list:
        return accounts.works(user)

    @app.put("/me/works/{work_id}", dependencies=keyed)
    def save_my_work(work_id: int, body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        job_id = str(body.get("job_id") or "")
        if re.fullmatch(r"[0-9a-f]{12}", job_id):
            owner = find(job_id).user_id  # 404 for a song the server no longer has
            if owner is None:
                # Uploaded without a login (an older app, or before owners were recorded):
                # the first member to save it to a library becomes its owner.
                owner = store.claim_owner(job_id, user.id)
                if owner == user.id:
                    accounts.set_experiment_owner(job_id, user.id)
            if owner != user.id:
                raise HTTPException(403, "다른 사람이 만든 악보는 내 보관함에 넣을 수 없어요")
        return accounts.save_work(user, work_id, body)

    @app.delete("/me/works/{work_id}", dependencies=keyed)
    def delete_my_work(work_id: int, user: User = Depends(current_user)) -> dict:
        return {"deleted": accounts.delete_work(user, work_id)}

    @app.patch("/me/works/{work_id}", dependencies=keyed)
    def rename_my_work(work_id: int, body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        accounts.rename_my_work(user, work_id, str(body.get("title", "")))
        return {"ok": True}

    @app.get("/me/folders", dependencies=keyed)
    def my_folders(user: User = Depends(current_user)) -> list:
        return accounts.folders(user)

    @app.post("/me/folders", dependencies=keyed, status_code=201)
    def create_folder(body: dict = Body(...), user: User = Depends(current_user)) -> list:
        return accounts.name_folder(user, body.get("name"))

    @app.patch("/me/folders/{folder_id}", dependencies=keyed)
    def rename_folder(folder_id: int, body: dict = Body(...), user: User = Depends(current_user)) -> list:
        return accounts.name_folder(user, body.get("name"), folder_id)

    @app.delete("/me/folders/{folder_id}", dependencies=keyed)
    def delete_folder(folder_id: int, user: User = Depends(current_user)) -> list:
        return accounts.delete_folder(user, folder_id)

    @app.put("/me/folder-items", dependencies=keyed)
    def move_works(body: dict = Body(...), user: User = Depends(current_user)) -> list:
        if "folder_id" not in body:
            raise HTTPException(422, "Missing destination")
        return accounts.move_works(user, body.get("work_ids"), body["folder_id"])

    @app.get("/me/works/{work_id}/shared", dependencies=keyed)
    def work_shared(work_id: int, user: User = Depends(current_user)) -> dict:
        return {"shared": accounts.work_shared(user, work_id)}

    # ---- bands ----
    @app.get("/bands", dependencies=keyed)
    def my_bands(user: User = Depends(current_user)) -> list:
        return accounts.bands_of(user)

    @app.post("/bands", status_code=201, dependencies=keyed)
    def create_band(body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        return accounts.create_band(user, str(body.get("name", "")), body.get("instruments") or str(body.get("instrument", "")))

    @app.post("/bands/join", dependencies=keyed)
    def join_band(body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        return accounts.join(user, str(body.get("code", "")), body.get("instruments") or str(body.get("instrument", "")))

    @app.get("/bands/{band_id}", dependencies=keyed)
    def band_detail(band_id: int, user: User = Depends(current_user)) -> dict:
        return accounts.detail(user, band_id)

    @app.patch("/bands/{band_id}", dependencies=keyed)
    def rename_band(band_id: int, body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        return accounts.rename_band(user, band_id, str(body.get("name", "")))

    @app.post("/bands/{band_id}/leave", dependencies=keyed)
    def leave_band(band_id: int, user: User = Depends(current_user)) -> dict:
        accounts.leave(user, band_id)
        return {"ok": True}

    @app.post("/bands/{band_id}/scores", dependencies=keyed)
    def share_score(band_id: int, body: dict = Body(...), user: User = Depends(current_user)) -> dict:
        if "work_id" not in body:
            raise HTTPException(422, "work_id is required")
        # solo practice scores stay with their owner
        # the library says personal, or the job does: the same rule as the start-up repair (#111 review)
        in_library = accounts.library_work(user, body.get("work_id"))
        job_id = body.get("job_id") or (in_library or {}).get("job_id")
        shared_job = store.get(str(job_id)) if job_id else None
        if (in_library is not None and in_library["personal"]) or (shared_job is not None and shared_job.mode == "personal"):
            raise HTTPException(409, "개인 연습용 악보는 밴드에 공유할 수 없어요")
        return {"created": accounts.share(user, band_id, body)}

    @app.patch("/bands/{band_id}/scores/{score_id}", dependencies=keyed)
    def rename_score(band_id: int, score_id: int, body: dict = Body(...),
                     user: User = Depends(current_user)) -> dict:
        accounts.rename_score(user, band_id, score_id, str(body.get("title", "")))
        return {"ok": True}

    # ---- laptop agent (ROCKY_RUNNER=agent): server/agent/rocky_agent.py ----
    if hasattr(runner, "next_request"):
        @app.get("/agent/next", dependencies=[Depends(check_key)])
        def agent_next(agent: str):
            req = runner.next_request(agent[:80])
            return req if req is not None else Response(status_code=204)

        @app.post("/agent/requests/{rid}/heartbeat", dependencies=[Depends(check_key)])
        def agent_heartbeat(rid: str, body: dict = Body(...)) -> dict:
            result = runner.heartbeat(rid, str(body.get("agent", ""))[:80], body.get("note"))
            if result == "cancel":
                raise HTTPException(410, "job cancellation requested")
            if not result:
                raise HTTPException(409, "request is gone or taken by another agent")
            return {"ok": True}

        @app.post("/agent/requests/{rid}/done", dependencies=[Depends(check_key)])
        def agent_done(rid: str, body: dict = Body(...)) -> dict:
            if not runner.finish(rid, str(body.get("agent", ""))[:80], str(body.get("phase", "")),
                                 str(body.get("log", ""))):
                raise HTTPException(409, "request is gone or taken by another agent")
            return {"ok": True}

    return app


def app_from_env() -> FastAPI:
    return create_app(mailer=mailer_from_env())
