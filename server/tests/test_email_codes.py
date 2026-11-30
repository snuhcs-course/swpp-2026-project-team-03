"""이메일 인증코드: 회원가입 확인과 비밀번호 찾기."""

import hashlib
import re
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from rocky_server.accounts import Accounts
from rocky_server.app import create_app
from rocky_server.jobs import JobStore
from rocky_server.mailer import MemoryMailer, code_mail

from fake_pipeline import FakeRunner


class Clock:
    def __init__(self):
        self.t = 1_800_000_000_000

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    monkeypatch.delenv("ROCKY_EMAIL_VERIFY", raising=False)
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    clock = Clock()
    acc = Accounts(store.root / "rocky.db", clock=clock)
    mail = MemoryMailer()
    c = TestClient(create_app(store, FakeRunner(), start_worker=False, accounts=acc, mailer=mail))
    c.headers["X-Rocky-Key"] = "k"
    return c, acc, mail, clock


def last_code(mail, count=None):
    # Reset mails go out after the answer (background thread): wait for them.
    for _ in range(100):
        if mail.sent and (count is None or len(mail.sent) >= count):
            break
        time.sleep(0.02)
    return re.search(r"\b(\d{6})\b", mail.sent[-1][2]).group(1)


def signup_body(code, email="new@snu.ac.kr", nickname="새회원"):
    return {"email": email, "password": "band2026", "nickname": nickname, "code": code}


def test_options_say_codes_are_needed(env):
    c, *_ = env
    assert c.get("/auth/options").json() == {"email_verification": True, "password_reset": True}


def test_sign_up_needs_the_emailed_code(env):
    c, acc, mail, _ = env
    assert c.post("/auth/signup", json=signup_body("")).json()["field"] == "code"
    r = c.post("/auth/email-code", json={"email": "New@snu.ac.kr", "purpose": "signup"})
    assert r.status_code == 200 and r.json()["sent"] is True
    to, subject, body = mail.sent[-1]
    code = last_code(mail)
    assert to == "new@snu.ac.kr" and code in subject and "10분" in body
    wrong = "000000" if code != "000000" else "111111"
    assert c.post("/auth/email-code/verify", json={"email": "new@snu.ac.kr", "purpose": "signup", "code": wrong}).status_code == 422
    assert c.post("/auth/email-code/verify", json={"email": "new@snu.ac.kr", "purpose": "signup", "code": code}).json() == {"ok": True}
    r = c.post("/auth/signup", json=signup_body(code))
    assert r.status_code == 201, r.text
    # The code is used up with the account.
    assert c.post("/auth/signup", json=signup_body(code, nickname="또회원")).status_code == 409  # email taken


def test_failed_sign_up_keeps_the_code(env):
    c, acc, mail, _ = env
    acc.email_verification = False
    acc.sign_up("old@snu.ac.kr", "band2026", "있는닉", [])
    acc.email_verification = True
    c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"})
    code = last_code(mail)
    r = c.post("/auth/signup", json=signup_body(code, nickname="있는닉"))
    assert r.status_code == 409 and r.json()["field"] == "nickname"
    assert c.post("/auth/signup", json=signup_body(code)).status_code == 201


def test_registered_email_gets_no_signup_code(env):
    c, acc, mail, _ = env
    acc.email_verification = False
    acc.sign_up("old@snu.ac.kr", "band2026", "기존회원", [])
    acc.email_verification = True
    r = c.post("/auth/email-code", json={"email": "old@snu.ac.kr", "purpose": "signup"})
    assert r.status_code == 409 and r.json()["field"] == "email" and mail.sent == []


def test_code_expires_and_resend_waits(env):
    c, acc, mail, clock = env
    c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"})
    again = c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"})
    assert again.status_code == 429 and "초 뒤" in again.json()["detail"]
    code = last_code(mail)
    clock.t += 11 * 60_000
    assert c.post("/auth/signup", json=signup_body(code)).json()["field"] == "code"
    assert c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"}).status_code == 200


def test_five_wrong_codes_need_a_new_one(env):
    c, acc, mail, _ = env
    c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"})
    code = last_code(mail)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert c.post("/auth/signup", json=signup_body(wrong)).status_code == 422
    r = c.post("/auth/signup", json=signup_body(code))
    assert r.status_code == 429 and r.json()["field"] == "code"


def test_hourly_limit(env):
    c, acc, mail, clock = env
    for _ in range(5):
        assert c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"}).status_code == 200
        clock.t += 61_000
    assert c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"}).status_code == 429
    clock.t += 3_600_000
    assert c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"}).status_code == 200


def test_password_reset_changes_password_and_logs_out(env):
    c, acc, mail, _ = env
    acc.email_verification = False
    token = c.post("/auth/signup", json={"email": "me@snu.ac.kr", "password": "band2026", "nickname": "나야"}).json()["token"]
    acc.email_verification = True
    assert c.post("/auth/email-code", json={"email": "me@snu.ac.kr", "purpose": "reset"}).status_code == 200
    code = last_code(mail)
    assert "비밀번호" in mail.sent[-1][1]
    bad = c.post("/auth/password-reset", json={"email": "me@snu.ac.kr", "code": code, "password": "short"})
    assert bad.status_code == 422 and bad.json()["field"] == "password"
    r = c.post("/auth/password-reset", json={"email": "me@snu.ac.kr", "code": code, "password": "newpass2026"})
    assert r.status_code == 200
    assert c.get("/me", headers={"Authorization": "Bearer " + token}).status_code == 401  # logged out everywhere
    assert c.post("/auth/login", json={"email": "me@snu.ac.kr", "password": "band2026"}).status_code == 401
    assert c.post("/auth/login", json={"email": "me@snu.ac.kr", "password": "newpass2026"}).status_code == 200
    again = c.post("/auth/password-reset", json={"email": "me@snu.ac.kr", "code": code, "password": "other2026"})
    assert again.status_code == 422  # a code works once


def test_reset_for_unknown_email_looks_the_same_but_sends_nothing(env):
    c, acc, mail, _ = env
    r = c.post("/auth/email-code", json={"email": "nobody@snu.ac.kr", "purpose": "reset"})
    assert r.status_code == 200 and r.json()["sent"] is True
    time.sleep(0.2)
    assert mail.sent == []
    r = c.post("/auth/password-reset", json={"email": "nobody@snu.ac.kr", "code": "123456", "password": "newpass2026"})
    assert r.status_code == 422 and r.json()["field"] == "code"


def test_existing_members_still_log_in(env):
    c, acc, mail, _ = env
    acc.email_verification = False
    c.post("/auth/signup", json={"email": "old@snu.ac.kr", "password": "band2026", "nickname": "예전회원"})
    acc.email_verification = True  # turned on later: earlier accounts are untouched
    assert c.post("/auth/login", json={"email": "old@snu.ac.kr", "password": "band2026"}).status_code == 200


def test_mail_failure_lets_the_member_try_again(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    c = TestClient(create_app(store, FakeRunner(), start_worker=False,
                              accounts=Accounts(store.root / "rocky.db"), mailer=MemoryMailer(fail=True)))
    c.headers["X-Rocky-Key"] = "k"
    r = c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"})
    assert r.status_code == 502
    assert c.post("/auth/email-code", json={"email": "new@snu.ac.kr", "purpose": "signup"}).status_code == 502  # not 429


def test_without_mail_settings_nothing_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    c = TestClient(create_app(store, FakeRunner(), start_worker=False, accounts=Accounts(store.root / "rocky.db")))
    c.headers["X-Rocky-Key"] = "k"
    assert c.get("/auth/options").json() == {"email_verification": False, "password_reset": False}
    assert c.post("/auth/signup", json={"email": "a@snu.ac.kr", "password": "band2026", "nickname": "에이"}).status_code == 201
    assert c.post("/auth/email-code", json={"email": "b@snu.ac.kr", "purpose": "signup"}).status_code == 503


def test_verify_can_be_turned_off_but_reset_stays(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    monkeypatch.setenv("ROCKY_EMAIL_VERIFY", "0")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    c = TestClient(create_app(store, FakeRunner(), start_worker=False,
                              accounts=Accounts(store.root / "rocky.db"), mailer=MemoryMailer()))
    c.headers["X-Rocky-Key"] = "k"
    assert c.get("/auth/options").json() == {"email_verification": False, "password_reset": True}


def test_mail_text():
    subject, body = code_mail("signup", "123456")
    assert "123456" in subject and "회원가입" in body


def test_reset_limits_are_the_same_for_registered_and_unknown_addresses(env):
    """Review #73: a second request within 60 s must not tell registered (429) from unknown (200)."""
    c, acc, mail, clock = env
    acc.email_verification = False
    acc.sign_up("me@snu.ac.kr", "band2026", "나야", [])
    acc.email_verification = True

    def answers(email):
        out = []
        for _ in range(2):
            r = c.post("/auth/email-code", json={"email": email, "purpose": "reset"})
            out.append((r.status_code, r.json().get("field"), re.sub(r"\d+", "N", str(r.json().get("detail")))))
        for _ in range(4):  # up to the hourly limit
            clock.t += 61_000
            r = c.post("/auth/email-code", json={"email": email, "purpose": "reset"})
            out.append((r.status_code, r.json().get("detail")))
        clock.t += 61_000
        r = c.post("/auth/email-code", json={"email": email, "purpose": "reset"})
        out.append((r.status_code, r.json().get("detail")))
        return out

    start = clock.t
    known = answers("me@snu.ac.kr")
    clock.t = start
    unknown = answers("nobody@snu.ac.kr")
    assert known == unknown
    assert known[1][0] == 429 and known[-1][0] == 429


def test_wrong_reset_code_answers_the_same_for_unknown_address(env):
    c, acc, mail, _ = env
    acc.email_verification = False
    acc.sign_up("me@snu.ac.kr", "band2026", "나야", [])
    acc.email_verification = True
    for email in ("me@snu.ac.kr", "nobody@snu.ac.kr"):
        c.post("/auth/email-code", json={"email": email, "purpose": "reset"})
    known = c.post("/auth/password-reset", json={"email": "me@snu.ac.kr", "code": "000000", "password": "newpass2026"})
    unknown = c.post("/auth/password-reset", json={"email": "nobody@snu.ac.kr", "code": "000000", "password": "newpass2026"})
    if last_code(mail) != "000000":
        assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())


def test_stored_code_cannot_be_found_from_the_db_alone(tmp_path):
    """Review #73: the DB keeps an HMAC with a key that is not in the DB, so trying all codes offline fails."""
    acc = Accounts(tmp_path / "rocky.db")
    code = acc.new_email_code("new@snu.ac.kr", "signup")
    stored = sqlite3.connect(tmp_path / "rocky.db").execute("SELECT code_hash FROM email_codes").fetchone()[0]
    assert stored != hashlib.sha256(f"signup:new@snu.ac.kr:{code}".encode()).hexdigest()
    # A second server with another key (what an attacker without the key has) cannot check codes either.
    other = Accounts(tmp_path / "rocky.db")
    with pytest.raises(Exception):
        other.check_email_code("new@snu.ac.kr", "signup", code)
    acc.check_email_code("new@snu.ac.kr", "signup", code)


def test_reset_mail_failure_is_quiet(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKY_API_KEY", "k")
    store = JobStore(tmp_path / "app", tmp_path / "runs", tmp_path / "input")
    acc = Accounts(store.root / "rocky.db")
    acc.sign_up("me@snu.ac.kr", "band2026", "나야", [])
    c = TestClient(create_app(store, FakeRunner(), start_worker=False, accounts=acc, mailer=MemoryMailer(fail=True)))
    c.headers["X-Rocky-Key"] = "k"
    assert c.post("/auth/email-code", json={"email": "me@snu.ac.kr", "purpose": "reset"}).status_code == 200
