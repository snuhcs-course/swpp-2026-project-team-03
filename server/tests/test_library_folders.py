from test_one_phone_and_library import auth, done_job, env, sign_up, login


def save(c, store, session, work_id):
    body = {"job_id": done_job(store).id, "title": "곡", "instruments": ["piano"]}
    assert c.put(f"/me/works/{work_id}", headers=auth(session), json=body).is_success
    return body


def test_organization_survives_resync_and_login(env):
    c, store, *_ = env
    user = sign_up(c)
    song = save(c, store, user, 11)
    save(c, store, user, 12)
    h = auth(user)
    assert c.get("/me/folders", headers=h).json() == []
    first = c.post("/me/folders", headers=h, json={"name": " 연습 "}).json()[0]
    a = first["id"]
    assert first == {"id": a, "name": "연습", "work_ids": []}
    b = c.post("/me/folders", headers=h, json={"name": "공연"}).json()[1]["id"]
    def move(ids, folder):
        return c.put("/me/folder-items", headers=h, json={"work_ids": ids, "folder_id": folder})
    assert move([12, 11], a).json()[0]["work_ids"] == [11, 12]
    assert move([11, 404], b).status_code == 404
    assert c.get("/me/folders", headers=h).json()[0]["work_ids"] == [11, 12]
    assert move([12], b).json()[0]["work_ids"] == [11]
    assert move([12], None).json()[1]["work_ids"] == []
    c.put("/me/works/11", headers=h, json={**song, "title": "new title"})
    c.patch(f"/me/folders/{a}", headers=h, json={"name": "셋리스트"})
    h = auth(login(c, "phone-B", force=True).json())
    assert c.get("/me/folders", headers=h).json()[0] == {"id": a, "name": "셋리스트", "work_ids": [11]}
    assert len(c.delete(f"/me/folders/{a}", headers=h).json()) == 1
    assert len(c.get("/me/works", headers=h).json()) == 2
    move([11], b)
    c.delete("/me/works/11", headers=h)
    assert c.get("/me/folders", headers=h).json()[0]["work_ids"] == []


def test_private_folders_and_validation(env):
    c, store, *_ = env
    a = sign_up(c)
    b = sign_up(c, "phone-B", "b@snu.ac.kr", "비비")
    save(c, store, a, 15)
    assert c.get("/me/folders").status_code == 401
    for bad in ["   ", "\u200d", "한" * 31, 4, "a\nb"]:
        assert c.post("/me/folders", json={"name": bad}, headers=auth(a)).status_code == 422
    def create(s, name):
        return c.post("/me/folders", json={"name": name}, headers=auth(s))
    fid = create(a, "Band").json()[0]["id"]
    assert create(a, " band ").status_code == 409
    other = create(b, "band").json()[0]["id"]
    assert c.patch(f"/me/folders/{fid}", headers=auth(b), json={"name": "X"}).status_code == 404
    assert c.delete(f"/me/folders/{fid}", headers=auth(b)).status_code == 404
    for s, target in [(a, other), (b, other)]:
        assert c.put("/me/folder-items", headers=auth(s),
                     json={"work_ids": [15], "folder_id": target}).status_code == 404
    for body in [{"work_ids": [15]}, {"work_ids": [True], "folder_id": fid}, {"folder_id": None}]:
        assert c.put("/me/folder-items", headers=auth(a), json=body).status_code == 422
