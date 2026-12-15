"""Problem reports from the app's ⋮ menu and My info (beta plan I10)."""

import pytest
from fastapi.testclient import TestClient

from rocky_server.accounts import Accounts
from rocky_server.app import create_app
from rocky_server.jobs import JobStore

from fake_pipeline import FakeRunner


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    acc = Accounts(store.root / "rocky.db")
    c = TestClient(create_app(store, FakeRunner(), start_worker=False, accounts=acc))
    c.headers["X-Rocky-Key"] = "k"
    return c, acc


def sign_up(c):
    r = c.post("/auth/signup", json={"email": "a@snu.ac.kr", "password": "band2026", "nickname": "에이", "device": "p"})
    return {"Authorization": "Bearer " + r.json()["token"]}, r.json()["user"]["id"]


def test_report_is_saved_with_the_member_and_the_phone(env):
    c, acc = env
    auth, uid = sign_up(c)
    r = c.post("/bug-reports", headers=auth, json={
        "what": "공유 버튼을 눌러도 아무 일이 없어요", "steps": "보관함 → ⋮ → 밴드에 공유", "contact": "010-0000-0000",
        "screen": "result", "job_id": "0123456789ab", "app_version": "1.3", "device": "SM-S901N", "os": "Android 14"})
    assert r.status_code == 201
    item = c.get("/bug-reports").json()["items"][0]
    assert item["id"] == r.json()["id"]
    assert item["user_id"] == uid and item["screen"] == "result" and item["job_id"] == "0123456789ab"
    assert item["what"].startswith("공유 버튼")
    # 연락처는 API로 내보내지 않는다 (API 키가 앱 안에 있으므로). DB에는 남아 있다.
    assert "contact" not in item and item["has_contact"] is True
    assert acc.db.execute("SELECT contact FROM bug_reports").fetchone()[0] == "010-0000-0000"
    assert (item["app_version"], item["device"], item["os"]) == ("1.3", "SM-S901N", "Android 14")


def test_report_without_login_or_job_still_works(env):
    c, acc = env
    assert c.post("/bug-reports", json={"what": "로그인이 안 돼요", "job_id": "not-a-job"}).status_code == 201
    item = c.get("/bug-reports").json()["items"][0]
    assert item["user_id"] is None and item["job_id"] is None and item["steps"] == ""


def test_empty_report_is_refused_and_long_text_is_cut(env):
    c, acc = env
    for body in ({}, {"what": "   "}, {"what": 3}):
        assert c.post("/bug-reports", json=body).status_code == 422
    c.post("/bug-reports", json={"what": "가" * 5000, "contact": "x" * 500})
    item = c.get("/bug-reports").json()["items"][0]
    assert len(item["what"]) == 2000
    assert len(acc.db.execute("SELECT contact FROM bug_reports ORDER BY id DESC").fetchone()[0]) == 200


def test_reports_need_the_api_key(env):
    c, acc = env
    c.headers.pop("X-Rocky-Key")
    assert c.post("/bug-reports", json={"what": "x"}).status_code == 401
    assert c.get("/bug-reports").status_code == 401
