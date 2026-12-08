"""A score shared from a phone that has not opened it yet still reaches the band (2026-12-08 beta).

The app sent job_id null ("06.Redbone"), so other members saw a blank score. The server now takes the
job number from the sharer's library. Draft written with Claude (AI).
"""
from test_one_phone_and_library import auth, done_job, env, sign_up  # noqa: F401 - fixture

from rocky_server.accounts import Accounts

WORK = 1796717729826


def band_with_two(c):
    a = sign_up(c, "phone-A")
    b = sign_up(c, "phone-B", email="b@snu.ac.kr", nickname="드러머")
    band = c.post("/bands", json={"name": "밴드", "instrument": "guitar"}, headers=auth(a)).json()
    assert c.post("/bands/join", json={"code": band["invite_code"], "instrument": "drums"}, headers=auth(b)).status_code == 200
    return a, b, band["id"]


def save(c, s, job_id, personal=False):
    r = c.put(f"/me/works/{WORK}", headers=auth(s), json={
        "job_id": job_id, "title": "06. Redbone", "instruments": ["piano", "drums", "bass", "guitar"],
        "date": "2026.12.08 17:15", "original": ["piano", "drums", "bass", "guitar"], "personal": personal})
    assert r.status_code == 200, r.text


def share(c, s, band_id, job_id=None):
    return c.post(f"/bands/{band_id}/scores", headers=auth(s), json={
        "work_id": WORK, "title": "06.Redbone", "instruments": ["piano", "drums", "bass", "guitar"],
        "date": "2026.12.08 17:15", "original": ["piano", "drums", "bass", "guitar"], "job_id": job_id})


def test_share_without_job_number_takes_it_from_the_library(env):
    c, store, *_ = env
    a, b, band_id = band_with_two(c)
    job = done_job(store, "06. Redbone")
    save(c, a, job.id)
    assert share(c, a, band_id).json() == {"created": True}
    scores = c.get(f"/bands/{band_id}", headers=auth(b)).json()["scores"]
    assert [s["job_id"] for s in scores] == [job.id]


def test_sharing_again_fills_a_missing_job_number(env):
    c, store, acc, _ = env
    a, b, band_id = band_with_two(c)
    share(c, a, band_id)  # not in the library yet: shared without a job number
    assert c.get(f"/bands/{band_id}", headers=auth(b)).json()["scores"][0]["job_id"] is None
    job = done_job(store, "06. Redbone")
    save(c, a, job.id)
    assert share(c, a, band_id).json() == {"created": False}
    assert c.get(f"/bands/{band_id}", headers=auth(b)).json()["scores"][0]["job_id"] == job.id


def test_personal_scores_found_in_the_library_are_still_refused(env):
    c, store, *_ = env
    a, b, band_id = band_with_two(c)
    job = store.create("solo", "", ["drums"], mode="personal")
    store.update(job, state="complete")
    save(c, a, job.id, personal=True)
    assert share(c, a, band_id).status_code == 409


def test_start_repairs_scores_shared_without_a_job_number(env):
    c, store, acc, _ = env
    a, b, band_id = band_with_two(c)
    job = done_job(store, "06. Redbone")
    save(c, a, job.id)
    with acc.lock:
        acc.db.execute(
            "INSERT INTO shared_scores (band_id, work_id, job_id, title, instruments, work_date, original, shared_by,"
            " shared_at) VALUES (?, ?, NULL, '06.Redbone', 'piano', '', '', (SELECT id FROM users WHERE email = ?), 0)",
            (band_id, WORK, "a@snu.ac.kr"))
    again = Accounts(store.root / "rocky.db")  # the server starting again on the same DB
    row = again.db.execute("SELECT job_id FROM shared_scores WHERE work_id = ?", (WORK,)).fetchone()
    assert row["job_id"] == job.id


def test_personal_in_the_library_is_refused_even_if_the_job_is_gone(env):
    c, store, *_ = env
    a, b, band_id = band_with_two(c)
    job = store.create("solo", "", ["drums"], mode="personal")
    store.update(job, state="complete")
    save(c, a, job.id, personal=True)
    (store.root / f"{job.id}.json").unlink()  # the job record is gone, the library entry stays
    assert store.get(job.id) is None
    assert share(c, a, band_id).status_code == 409
