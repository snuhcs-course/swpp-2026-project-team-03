import json

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from test_auto_save_work import auth, env, finish, sign_up, upload
from rocky_server.push import ApplePush

DEVICE = {"token": "7f" * 32, "topic": "com.team3.rocky", "lang": "en"}


@pytest.fixture
def configured(tmp_path, monkeypatch):
    private = ec.generate_private_key(ec.SECP256R1())
    key = tmp_path / "test.p8"
    key.write_bytes(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    monkeypatch.setenv("ROCKY_APNS_KEY_FILE", str(key))
    monkeypatch.setenv("ROCKY_APNS_KEY_ID", "test-key")
    monkeypatch.setenv("ROCKY_APNS_TEAM_ID", "test-team")
    monkeypatch.setenv("ROCKY_APNS_TOPIC", DEVICE["topic"])
    monkeypatch.setenv("ROCKY_APNS_ENV", "sandbox")
    return private.public_key()


def test_inactive(env):
    c, *_ = env
    assert c.put("/me/push", json=DEVICE, headers=auth(sign_up(c))).json() == {"enabled": False}


def test_finished_once(configured, env):
    c, store, acc, _ = env
    s = sign_up(c)
    assert c.put("/me/push", json=DEVICE).status_code == 401
    assert c.put("/me/push", json={**DEVICE, "token": "/" * 64}, headers=auth(s)).status_code == 400
    for _ in range(2):
        assert c.put("/me/push", json=DEVICE, headers=auth(s)).json() == {"enabled": True}
    job = upload(c, s)
    push = ApplePush(acc)
    requests = []
    with httpx.Client(transport=httpx.MockTransport(lambda r: requests.append(r) or httpx.Response(200))) as client:
        assert not push.drain_one(client)
        finish(store, job)
        assert push.drain_one(client)
        finish(store, job)
        assert not push.drain_one(client)
    req, = requests
    assert str(req.url) == "https://api.sandbox.push.apple.com/3/device/" + DEVICE["token"]
    assert req.headers["apns-topic"] == DEVICE["topic"]
    assert req.headers["apns-push-type"] == "alert"
    assert jwt.decode(req.headers["authorization"].split()[1], configured, algorithms=["ES256"])["iss"] == "test-team"
    assert json.loads(req.content)["job_id"] == job
    assert json.loads(req.content)["aps"]["sound"] == "default"


@pytest.mark.parametrize("logout", [True, False])
def test_retry_and_revoke(configured, env, logout):
    c, store, acc, _ = env
    s = sign_up(c)
    c.put("/me/push", json=DEVICE, headers=auth(s))
    finish(store, upload(c, s))
    push = ApplePush(acc)
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as client:
        assert push.drain_one(client)
        assert not push.drain_one(client)
    acc.db.execute("UPDATE apple_alerts SET due=0")
    if logout:
        acc.logout(s["token"])
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(410))) as client:
        assert push.drain_one(client) == (not logout)
    assert acc.db.execute("SELECT * FROM apple_devices").fetchone() is None
    assert acc.db.execute("SELECT * FROM apple_alerts").fetchone() is None
