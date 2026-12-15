"""Beta telemetry on the server: app events (beta plan I5) and API response times (I8)."""

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from rocky_server.accounts import Accounts
from rocky_server.app import create_app
from rocky_server.jobs import JobStore
from rocky_server.telemetry import MAX_EVENTS, RequestLog, clean_event

from fake_pipeline import FakeRunner


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    acc = Accounts(store.root / "rocky.db")
    app = create_app(store, FakeRunner(), start_worker=False, accounts=acc)
    c = TestClient(app)
    c.headers["X-Rocky-Key"] = "k"
    return c, acc, app


def sign_up(c, email="a@snu.ac.kr", nick="에이"):
    r = c.post("/auth/signup", json={"email": email, "password": "band2026", "nickname": nick, "device": "p"})
    return {"Authorization": "Bearer " + r.json()["token"]}, r.json()["user"]["id"]


def rows(acc, table):
    return [dict(r) for r in acc.db.execute(f"SELECT * FROM {table} ORDER BY id")]


# ---------- I5 app events ----------

def test_events_are_saved_with_the_member_and_the_phone(env):
    c, acc, _ = env
    auth, uid = sign_up(c)
    r = c.post("/events", headers=auth, json={
        "app_version": "1.6", "device": "SM-S901N", "os": "Android 14",
        "events": [
            {"name": "app_open", "at": 1796000000000},
            {"name": "progress_shown", "at": 1796000001000, "job_id": "0123456789ab",
             "props": {"stage": "transcribe", "percent": 42}},
            {"name": "upload_done", "props": {"duration_ms": 5321, "size": 4200000}},
        ]})
    assert r.status_code == 200 and r.json() == {"saved": 3, "skipped": 0}
    saved = rows(acc, "app_events")
    assert [e["event"] for e in saved] == ["app_open", "progress_shown", "upload_done"]
    assert all(e["user_id"] == uid and e["app_version"] == "1.6" and e["device"] == "SM-S901N"
               and e["os"] == "Android 14" for e in saved)
    assert saved[0]["client_at"] == 1796000000000 and saved[2]["client_at"] is None
    assert saved[1]["job_id"] == "0123456789ab"
    assert json.loads(saved[1]["props_json"]) == {"stage": "transcribe", "percent": 42}
    assert all(e["created_at"] > 1_700_000_000_000 for e in saved)  # server time in ms


def test_events_before_login_have_no_account(env):
    c, acc, _ = env
    r = c.post("/events", json={"events": [{"name": "app_open"}, {"name": "screen_view", "props": {"screen": "login"}}]})
    assert r.json()["saved"] == 2
    assert [e["user_id"] for e in rows(acc, "app_events")] == [None, None]


def test_an_expired_token_still_saves_the_events_without_an_account(env):
    c, acc, _ = env
    r = c.post("/events", headers={"Authorization": "Bearer gone"}, json={"events": [{"name": "app_open"}]})
    assert r.status_code == 200 and rows(acc, "app_events")[0]["user_id"] is None


def test_unknown_events_are_skipped_not_saved(env):
    c, acc, _ = env
    r = c.post("/events", json={"events": [{"name": "app_open"}, {"name": "made_up"}, "x", {"props": {}}]})
    assert r.json() == {"saved": 1, "skipped": 3}
    assert len(rows(acc, "app_events")) == 1


def test_personal_and_odd_properties_are_dropped(env):
    c, acc, _ = env
    c.post("/events", json={"events": [{"name": "file_picked", "props": {
        "format": "mp3", "duration": 213.5, "title": "우연을 믿어요", "filename": "song.mp3", "email": "a@b.c",
        "Bad-Key": 1, "nested": {"a": 1}, "instruments": ["guitar", "bass", {"x": 1}], "long": "가" * 500, "none": None}}]})
    props = json.loads(rows(acc, "app_events")[0]["props_json"])
    assert props == {"format": "mp3", "duration": 213.5, "instruments": ["guitar", "bass"], "long": "가" * 80}


def test_a_bad_job_id_or_clock_is_not_stored():
    row = clean_event({"name": "result_opened", "job_id": "../../etc", "at": "yesterday"}, 1)
    assert row["job_id"] is None and row["client_at"] is None
    assert clean_event({"name": "result_opened", "at": True}, 1)["client_at"] is None


def test_events_need_the_api_key_and_a_list(env):
    c, _, _ = env
    assert c.post("/events", json={"events": []}, headers={"X-Rocky-Key": "wrong"}).status_code == 401
    assert c.post("/events", json={"events": "app_open"}).status_code == 422
    assert c.post("/events", json={"events": [{"name": "app_open"}] * (MAX_EVENTS + 1)}).status_code == 413
    assert c.post("/events", json={"events": []}).json() == {"saved": 0, "skipped": 0}


def test_deleting_the_account_keeps_its_events_without_the_account(env):
    c, acc, _ = env
    auth, _ = sign_up(c)
    c.post("/events", headers=auth, json={"events": [{"name": "app_open"}]})
    assert c.post("/me/delete", headers=auth, json={"password": "band2026"}).status_code == 200
    assert rows(acc, "app_events")[0]["user_id"] is None


# ---------- I8 request log ----------

def test_each_request_is_timed_by_route_template(env):
    c, acc, app = env
    c.get("/health")
    c.get("/jobs/0123456789ab")              # 404, no such job
    c.get("/jobs/0123456789ab?email=a@b.c")  # the query never reaches the log
    c.get("/no/such/path")
    c.post("/events", json={"events": []}, headers={"X-Rocky-Key": "wrong"})
    assert app.state.request_log.flush() == 5
    log = rows(acc, "request_log")
    assert [(r["method"], r["route"], r["status"]) for r in log] == [
        ("GET", "/health", 200), ("GET", "/jobs/{job_id}", 404), ("GET", "/jobs/{job_id}", 404),
        ("GET", "(no route)", 404), ("POST", "/events", 401)]
    assert all(r["duration_ms"] >= 0 and r["created_at"] > 1_700_000_000_000 for r in log)
    assert not any("email" in r["route"] or "0123456789ab" in r["route"] for r in log)


def test_request_log_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_REQUEST_LOG", "0")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    acc = Accounts(store.root / "rocky.db")
    app = create_app(store, FakeRunner(), start_worker=False, accounts=acc)
    TestClient(app).get("/health")
    assert app.state.request_log is None and rows(acc, "request_log") == []


def test_the_writer_thread_saves_rows_and_stop_writes_the_rest(env):
    c, acc, _ = env
    log = RequestLog(acc.save_request_times, every_sec=0.05, batch=1000)
    log.start()
    log.add(1, "GET", "/health", 200, 1.0)
    deadline = time.time() + 3
    while not rows(acc, "request_log") and time.time() < deadline:
        time.sleep(0.02)
    assert len(rows(acc, "request_log")) == 1
    log.add(2, "GET", "/health", 200, 1.0)
    log.stop()
    assert len(rows(acc, "request_log")) == 2


def test_a_failing_write_never_breaks_requests_and_memory_stays_bounded():
    calls = []
    def broken(batch):
        calls.append(len(batch))
        raise RuntimeError("disk full")
    log = RequestLog(broken, max_pending=3)
    for i in range(5):
        log.add(i, "GET", "/x", 200, 1.0)
    assert log.dropped == 2
    assert log.flush() == 0 and calls == [3]   # rows dropped, error logged, nothing raised
    log.add(9, "GET", "/x", 200, 1.0)
    assert log.flush() == 0 and calls == [3, 1]


def test_the_lifespan_starts_and_stops_the_writer(env):
    _, acc, app = env
    with TestClient(app) as c:
        c.headers["X-Rocky-Key"] = "k"
        c.get("/health")
    # leaving the client runs the shutdown, which writes what was waiting
    assert any(r["route"] == "/health" for r in rows(acc, "request_log"))
    assert not any(t.name == "rocky-request-log" and t.is_alive() for t in threading.enumerate())


def test_the_beta_extract_exports_both_tables_with_the_event_name(env, tmp_path):
    import subprocess, sys
    from pathlib import Path
    c, acc, app = env
    c.post("/events", json={"events": [{"name": "app_open", "props": {"screen": "home"}}]})
    app.state.request_log.flush()
    db = acc.db.execute("PRAGMA database_list").fetchone()["file"]
    today = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 9 * 3600))
    script = Path(__file__).resolve().parents[1] / "ops" / "beta_extract.py"
    out = tmp_path / "out"
    subprocess.run([sys.executable, str(script), "--db", db, "--since", today, "--until", today, "--out", str(out)],
                   check=True, capture_output=True)
    events = (out / "app_events.csv").read_text(encoding="utf-8").splitlines()
    assert events[0].split(",")[4] == "event" and ",app_open," in events[1]
    assert "/events" in (out / "request_log.csv").read_text(encoding="utf-8")
