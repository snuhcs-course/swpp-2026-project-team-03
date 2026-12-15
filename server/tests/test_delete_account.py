"""회원 탈퇴 (POST /me/delete)."""

import pytest
from fastapi.testclient import TestClient

from rocky_server.accounts import Accounts
from rocky_server.app import create_app
from rocky_server.jobs import JobStore

from fake_pipeline import FakeRunner

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    acc = Accounts(store.root / "rocky.db")
    c = TestClient(create_app(store, FakeRunner(), start_worker=False, accounts=acc))
    c.headers["X-Rocky-Key"] = "k"
    return c, store, acc


def sign_up(c, email, nickname, device):
    r = c.post("/auth/signup", json={"email": email, "password": "band2026", "nickname": nickname, "device": device})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}, r.json()["user"]["id"]


def upload(c, auth):
    r = c.post("/jobs", files={"file": ("s.wav", b"RIFF....WAVE", "audio/wav")},
               data={"requested": "piano,drums", "lineup": "piano,drums"}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def save(c, auth, work_id, job):
    assert c.put(f"/me/works/{work_id}", headers=auth, json={"job_id": job, "title": f"곡{work_id}"}).status_code == 200


def test_wrong_password_deletes_nothing(env):
    c, store, acc = env
    a, _ = sign_up(c, "a@snu.ac.kr", "에이", "A")
    job = upload(c, a)
    r = c.post("/me/delete", headers=a, json={"password": "wrong"})
    assert r.status_code == 401 and r.json()["field"] == "password"
    assert c.get("/me", headers=a).status_code == 200 and store.get(job) is not None
    assert c.post("/me/delete", json={"password": "band2026"}).status_code == 401  # login needed


def test_delete_account_removes_the_account_and_its_own_songs(env):
    c, store, acc = env
    a, a_id = sign_up(c, "a@snu.ac.kr", "에이", "A")
    mine = upload(c, a)
    save(c, a, 1, mine)
    failed = upload(c, a)  # not in the library, but uploaded by this member
    c.put("/me/photo", headers=a, content=JPEG)
    c.put(f"/jobs/{mine}/rating", headers=a, json={"stars": 4, "comment": "좋아요"})
    c.post("/bug-reports", headers=a, json={"what": "버그", "contact": "010-1111-2222"})

    r = c.post("/me/delete", headers=a, json={"password": "band2026"})
    assert r.status_code == 200 and r.json()["deleted"] is True and r.json()["songs_deleted"] == 2

    assert c.get("/me", headers=a).status_code == 401  # session gone
    assert c.post("/auth/login", json={"email": "a@snu.ac.kr", "password": "band2026", "device": "A"}).status_code == 401
    assert store.get(mine) is None and store.get(failed) is None
    assert acc.db.execute("SELECT count(*) FROM works").fetchone()[0] == 0
    assert not (store.root / "photos" / f"{a_id}.jpg").exists()
    # ratings of the member's own songs go with the songs (NFR-07); problem reports stay without the account
    assert acc.db.execute("SELECT count(*) FROM ratings").fetchone()[0] == 0
    bug = acc.db.execute("SELECT user_id, contact, what FROM bug_reports").fetchone()
    assert tuple(bug) == (None, "", "버그")
    # the same email and nickname can sign up again
    sign_up(c, "a@snu.ac.kr", "에이", "A")


def test_band_keeps_going_and_keeps_shared_scores(env):
    c, store, acc = env
    a, a_id = sign_up(c, "a@snu.ac.kr", "에이", "A")
    b, b_id = sign_up(c, "b@snu.ac.kr", "비비", "B")
    band = c.post("/bands", headers=a, json={"name": "우리밴드", "instruments": ["guitar"]}).json()
    assert c.post("/bands/join", headers=b, json={"code": band["invite_code"], "instruments": ["bass"]}).status_code in (200, 201)
    shared = upload(c, a)
    save(c, a, 1, shared)
    r = c.post(f"/bands/{band['id']}/scores", headers=a, json={"work_id": 1, "job_id": shared, "title": "같이 칠 곡",
                                                               "instruments": ["guitar"], "date": "2026.11.29"})
    assert r.status_code in (200, 201), r.text
    solo = upload(c, a)
    save(c, a, 2, solo)
    c.put(f"/jobs/{shared}/rating", headers=a, json={"stars": 5})

    r = c.post("/me/delete", headers=a, json={"password": "band2026"}).json()
    assert r["songs_deleted"] == 1 and r["songs_kept_for_bands"] == 1

    detail = c.get(f"/bands/{band['id']}", headers=b).json()
    assert [m["nickname"] for m in detail["members"]] == ["비비"]
    assert acc.db.execute("SELECT owner_id FROM bands").fetchone()[0] == b_id
    assert acc.db.execute("SELECT shared_by FROM shared_scores").fetchone()[0] == b_id
    assert store.get(shared) is not None and store.get(shared).user_id is None  # still opens for the band
    assert store.get(solo) is None
    # the rating of a song that stays is kept, but anonymous
    assert tuple(acc.db.execute("SELECT rater, stars FROM ratings").fetchone()) == (0, 5)


def test_last_member_takes_the_band_with_them(env):
    c, store, acc = env
    a, _ = sign_up(c, "a@snu.ac.kr", "에이", "A")
    c.post("/bands", headers=a, json={"name": "혼자밴드", "instruments": ["drums"]})
    assert c.post("/me/delete", headers=a, json={"password": "band2026"}).status_code == 200
    assert acc.db.execute("SELECT count(*) FROM bands").fetchone()[0] == 0
