"""Beta telemetry on the server (Beta Testing Plan 3.2, 3.4).

I5  POST /events: app events (funnel, feature use, progress shown, errors, response times measured
    on the phone) sent by the app in batches and stored in the app_events table.
I8  request_log: one row per API request (route template, status code, time in ms), written by a
    middleware through RequestLog so that a request never waits for the database.

Nothing personal is stored: the account is the number from the login token, and event properties
are short scalar values whose names are not on the PERSONAL list (no email, nickname, song title or
file name, Beta Testing Plan 3.6).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time

# Beta Testing Plan 3.2, table "App events". An event with another name is skipped (counted, not saved),
# so a typo in the app shows up as "skipped" in the response instead of polluting the data.
EVENT_NAMES = frozenset({
    "app_open", "screen_view", "signup_done", "login_done", "mode_chosen", "instruments_chosen",
    "file_picked", "file_rejected", "upload_done", "upload_failed", "progress_shown",
    "job_left", "job_cancelled", "retry_tapped", "same_file_uploaded", "result_opened",
    "playback_started", "part_switched", "page_turned", "key_change_requested", "key_change_ready",
    "rating_sent", "library_opened", "band_created", "band_joined", "band_shared", "guide_opened",
    "bug_report_sent", "error_shown",
})
# Property names never stored even if an app version sends them (plan 3.6: no email, nickname, audio or file name).
PERSONAL = frozenset({"email", "nickname", "name", "title", "filename", "file_name", "file", "path",
                      "contact", "password", "token", "comment", "what", "steps"})

MAX_EVENTS = 200          # events in one POST /events
MAX_PROPS = 12            # properties in one event
MAX_TEXT = 80             # characters of a text property value
MAX_LIST = 8              # items of a list property (instruments)
PROP_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
JOB_ID = re.compile(r"[0-9a-f]{12}")


def _value(v):
    """A property value as stored: bool, number, short text, or a short list of those. None drops it."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if v == v and abs(v) < 1e15 else None  # no NaN / inf / absurd numbers
    if isinstance(v, str):
        return v[:MAX_TEXT]
    if isinstance(v, list):
        items = [_value(i) for i in v[:MAX_LIST] if not isinstance(i, (list, dict))]
        return [i for i in items if i is not None]
    return None


def clean_props(props) -> dict:
    if not isinstance(props, dict):
        return {}
    out = {}
    for key, raw in list(props.items())[:MAX_PROPS * 2]:
        if not isinstance(key, str) or not PROP_NAME.fullmatch(key) or key in PERSONAL:
            continue
        value = _value(raw)
        if value is not None:
            out[key] = value
        if len(out) >= MAX_PROPS:
            break
    return out


def clean_event(raw, now_ms: int) -> dict | None:
    """One event from the app as a row, or None if it is not a known event."""
    if not isinstance(raw, dict) or raw.get("name") not in EVENT_NAMES:
        return None
    at = raw.get("at")
    # the phone's clock: kept as sent (ms), unless it is clearly not a time
    client_at = int(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and 1e12 < at < 1e13 else None
    job_id = raw.get("job_id")
    props = clean_props(raw.get("props"))
    return {
        "name": raw["name"], "client_at": client_at, "created_at": now_ms,
        "job_id": job_id if isinstance(job_id, str) and JOB_ID.fullmatch(job_id) else None,
        "props_json": json.dumps(props, ensure_ascii=False, separators=(",", ":")) if props else "{}",
    }


def text(body: dict, key: str, limit: int) -> str:
    value = body.get(key)
    return value.strip()[:limit] if isinstance(value, str) else ""


class RequestLog:
    """Rows for the request_log table, written in batches by one background thread.

    The middleware only appends to a list (no lock on the database while a request is answered). The
    thread writes what has collected every `every_sec` seconds, or sooner when `batch` rows are waiting.
    If the database write fails, the rows are dropped and the error logged: timing data must never stop
    the API."""

    def __init__(self, write, every_sec: float = 5.0, batch: int = 200, max_pending: int = 20000):
        self._write, self.every, self.batch, self.max_pending = write, every_sec, batch, max_pending
        self._rows: list[tuple] = []
        self._cv = threading.Condition()
        self._thread: threading.Thread | None = None
        self._stop = False
        self.dropped = 0

    def add(self, created_at_ms: int, method: str, route: str, status: int, duration_ms: float) -> None:
        with self._cv:
            if len(self._rows) >= self.max_pending:  # the writer is stuck: keep memory bounded
                self.dropped += 1
                return
            self._rows.append((created_at_ms, method[:8], route[:120], int(status), round(duration_ms, 1)))
            if len(self._rows) >= self.batch:
                self._cv.notify()

    def flush(self) -> int:
        with self._cv:
            rows, self._rows = self._rows, []
        if not rows:
            return 0
        try:
            self._write(rows)
        except Exception:
            logging.exception("request_log: could not save %d rows", len(rows))
            return 0
        return len(rows)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="rocky-request-log", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._cv:
            self._stop = True
            self._cv.notify()
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None
        self.flush()

    def _run(self) -> None:
        while True:
            with self._cv:
                if not self._stop and len(self._rows) < self.batch:
                    self._cv.wait(self.every)
                stop = self._stop
            self.flush()
            if stop:
                return


def route_of(request) -> str:
    """The route template ("/jobs/{job_id}"), not the path: no ids or query values are stored, and rows
    of the same endpoint group together. Paths that match no route are stored as "(no route)"."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "(no route)"


def now_ms() -> int:
    return int(time.time() * 1000)
