"""My info follows the account to another phone: photo time and dark mode / language come back from GET /me."""

import pytest
from fastapi.testclient import TestClient

from rocky_server.accounts import Accounts
from rocky_server.app import create_app
from rocky_server.jobs import JobStore

from fake_pipeline import FakeRunner

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    client = TestClient(create_app(store, FakeRunner(), start_worker=False, accounts=Accounts(store.root / "rocky.db")))
    client.headers["X-Rocky-Key"] = "k"
    return client


def login(c, device, force=False):
    r = c.post("/auth/login", json={"email": "a@snu.ac.kr", "password": "band2026", "device": device, "force": force})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_my_info_comes_back_on_another_phone(c):
    r = c.post("/auth/signup", json={"email": "a@snu.ac.kr", "password": "band2026", "nickname": "에이", "device": "A"})
    a = {"Authorization": "Bearer " + r.json()["token"]}
    me = c.get("/me", headers=a).json()
    assert me["photo_at"] is None and me["settings"] == {"dark": None, "lang": None}

    c.patch("/me", headers=a, json={"nickname": "에이에이", "instruments": ["guitar", "bass"]})
    assert c.put("/me/photo", headers=a, content=JPEG).status_code == 200
    assert c.put("/me/settings", headers=a, json={"dark": False, "lang": "en"}).json() == {"dark": False, "lang": "en"}

    b = login(c, "B", force=True)  # the other phone takes over the account
    me = c.get("/me", headers=b).json()
    assert me["nickname"] == "에이에이" and sorted(me["instruments"]) == ["bass", "guitar"]
    assert isinstance(me["photo_at"], int)
    assert me["settings"] == {"dark": False, "lang": "en"}
    assert c.get(f"/users/{me['id']}/photo", headers=b).content == JPEG


def test_settings_change_only_what_is_sent_and_are_checked(c):
    r = c.post("/auth/signup", json={"email": "a@snu.ac.kr", "password": "band2026", "nickname": "에이", "device": "A"})
    a = {"Authorization": "Bearer " + r.json()["token"]}
    assert c.put("/me/settings", headers=a, json={"lang": "ko"}).json() == {"dark": None, "lang": "ko"}
    assert c.put("/me/settings", headers=a, json={"dark": True}).json() == {"dark": True, "lang": "ko"}
    assert c.put("/me/settings", headers=a, json={"lang": "fr"}).status_code == 422
    assert c.put("/me/settings", headers=a, json={"dark": "yes"}).status_code == 422
    assert c.put("/me/settings", json={"dark": True}).status_code == 401  # login required
