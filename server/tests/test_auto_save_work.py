"""A finished song is put into its uploader's library by the server, even if the app was closed or
killed while it was made (2026-12-05 beta check). Draft written with Claude (AI)."""
import time

from test_one_phone_and_library import auth, env, sign_up  # noqa: F401 - fixture

from rocky_server.app import library_entry
from rocky_server.jobs import Worker

WORK_ID = 1_796_462_026_055  # Work.id = the time the app made the job, in ms


def upload(c, s, work_id=WORK_ID, **form):
    data = {"requested": "piano,drums,bass,guitar", "lineup": "piano,drums,bass,guitar,guitar2",
            "title": "Final Countdown", **form}
    if work_id is not None:
        data["work_id"] = str(work_id)
    r = c.post("/jobs", data=data, files={"file": ("a.mp3", b"ID3" + b"0" * 64)}, headers=auth(s))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def finish(store, job_id):
    store.update(store.get(job_id), state="complete", finished_at=time.time())


def test_finished_song_appears_in_the_library_without_the_app(env):
    c, store, acc, _ = env
    s = sign_up(c)
    job_id = upload(c, s)
    assert c.get("/me/works", headers=auth(s)).json() == []  # not while it is being made
    finish(store, job_id)
    works = c.get("/me/works", headers=auth(s)).json()
    assert [(w["work_id"], w["job_id"], w["title"]) for w in works] == [(WORK_ID, job_id, "Final Countdown")]
    assert works[0]["date"] == "2026.12.05 18:13"
    assert works[0]["instruments"] == ["piano", "drums", "bass", "guitar", "guitar2"]


def test_the_apps_own_save_replaces_it_without_a_second_entry(env):
    c, store, acc, _ = env
    s = sign_up(c)
    job_id = upload(c, s)
    finish(store, job_id)
    body = {"job_id": job_id, "title": "내 제목", "instruments": ["piano", "drums", "bass", "guitar"],
            "date": "2026.12.05 18:13", "original": ["drums", "bass", "guitar"], "personal": False}
    assert c.put(f"/me/works/{WORK_ID}", json=body, headers=auth(s)).status_code == 200
    works = c.get("/me/works", headers=auth(s)).json()
    assert len(works) == 1 and works[0]["title"] == "내 제목"


def test_a_deleted_song_is_not_saved_again(env):
    c, store, acc, _ = env
    s = sign_up(c)
    job_id = upload(c, s)
    finish(store, job_id)
    assert c.delete(f"/me/works/{WORK_ID}", headers=auth(s)).json() == {"deleted": True}
    job = store.get(job_id)
    store.update(job, state="complete", finished_at=time.time() + 5)  # any later save of the job
    assert c.get("/me/works", headers=auth(s)).json() == []


def test_old_apps_and_songs_without_login_are_not_saved(env):
    c, store, acc, _ = env
    s = sign_up(c)
    old = upload(c, s, work_id=None)
    finish(store, old)
    anon = c.post("/jobs", data={"requested": "drums", "work_id": "123"}, files={"file": ("a.mp3", b"ID3" + b"0" * 64)})
    finish(store, anon.json()["id"])
    assert c.get("/me/works", headers=auth(s)).json() == []
    assert store.get(anon.json()["id"]).work_id is None


def test_songs_of_new_apps_are_not_abandoned(env):
    c, store, acc, _ = env
    s = sign_up(c)
    new, old = upload(c, s), upload(c, s, work_id=None)
    worker = Worker(store, runner=None, abandon_sec=10)
    worker.cancel = lambda job_id: store.update(store.get(job_id), state="cancelled")
    for j in (new, old):
        store.update(store.get(j), state="running")
        worker.seen(j, now=0)
    assert worker.drop_abandoned(now=100) == [old]
    assert store.get(new).state == "running"


def test_entry_follows_the_apps_rules_for_generated_and_guitar_parts(tmp_path):
    class J:
        id, title, mode, requested, work_id = "abc123abc123", "t", "band", ["guitar"], WORK_ID
        lineup, original = ["piano", "guitar", "guitar2"], []
    import json
    (tmp_path / "manifest.json").write_text(json.dumps({"original_parts": ["guitar"], "generated_targets": ["piano"],
                                                        "guitars_delivered": 2}))
    e = library_entry(J, tmp_path)
    assert e["original"] == ["guitar", "guitar2"] and e["unrecognized"] == []
    assert e["instruments"] == ["piano", "guitar", "guitar2"]
