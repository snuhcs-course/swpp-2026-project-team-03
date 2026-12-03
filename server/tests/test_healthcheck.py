"""Health check (server/ops/healthcheck.py, Beta plan I4): alert state and log writes."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "healthcheck", Path(__file__).resolve().parents[1] / "ops" / "healthcheck.py")
hc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hc)

T0 = datetime(2026, 12, 7, 14, 0, tzinfo=timezone(timedelta(hours=9)))
STEP = timedelta(minutes=5)


class Webhook:
    """Records posts; answers from `results` in order, then True."""

    def __init__(self, *results):
        self.results, self.sent, self.tried = list(results), [], []

    def __call__(self, text):
        self.tried.append(text)
        ok = self.results.pop(0) if self.results else True
        if ok:
            self.sent.append(text)
        return ok


@pytest.fixture(autouse=True)
def no_roster(tmp_path, monkeypatch):
    monkeypatch.setattr(hc, "DUTY_FILE", tmp_path / "missing.json")


def run(monitor, pattern):
    """pattern: one bool per 5-minute check, True = server answered."""
    for i, ok in enumerate(pattern):
        monitor.step(T0 + i * STEP, ok, None if ok else "HTTP 502")


def test_down_alert_after_two_failures_and_recovery():
    hook = Webhook()
    run(hc.Monitor(hook, fail_limit=2), [True, False, False, False, True])
    assert len(hook.sent) == 2
    assert "응답 없음: 2번 연속 실패" in hook.sent[0]
    assert "다시 응답함" in hook.sent[1] and "15분" in hook.sent[1]


def test_failed_down_alert_is_tried_again_at_the_next_failure():
    hook = Webhook(False)            # first post fails, later ones go through
    m = hc.Monitor(hook, fail_limit=2)
    run(m, [False, False])
    assert hook.sent == [] and m.alerted_at is None
    m.step(T0 + 2 * STEP, False, "HTTP 502")
    assert len(hook.sent) == 1 and "3번 연속 실패" in hook.sent[0]
    assert m.alerted_at == T0 + 2 * STEP


def test_failed_reminder_is_tried_again():
    hook = Webhook(True, False)      # down alert sent, first reminder fails
    m = hc.Monitor(hook, fail_limit=2, remind=timedelta(minutes=10))
    run(m, [False, False, False, False, False])
    assert [("아직" in s) for s in hook.sent] == [False, True]
    assert len(hook.tried) == 3


def test_failed_recovery_is_kept_until_sent():
    hook = Webhook(True, False, False)   # down sent; recovery fails twice
    m = hc.Monitor(hook, fail_limit=2)
    run(m, [False, False, True, True])
    assert m.recovery is not None and len(hook.sent) == 1
    m.step(T0 + 4 * STEP, True)
    assert m.recovery is None and "다시 응답함" in hook.sent[-1]


def test_down_again_before_recovery_was_sent_continues_the_same_outage():
    hook = Webhook(True, False)      # down sent; recovery fails
    m = hc.Monitor(hook, fail_limit=2, remind=timedelta(hours=1))
    run(m, [False, False, True, False])
    assert len(hook.sent) == 1        # no second "down" for the same outage
    assert m.down_since == T0 and m.recovery is None
    m.step(T0 + 4 * STEP, True)
    assert "약 20분" in hook.sent[-1]


def test_recovery_says_when_the_down_alert_never_went_out():
    hook = Webhook(False, False)     # both down attempts fail
    run(hc.Monitor(hook, fail_limit=2), [False, False, False, True])
    assert len(hook.sent) == 1 and "보내지 못했음" in hook.sent[0]


def test_short_blip_sends_nothing():
    hook = Webhook()
    run(hc.Monitor(hook, fail_limit=2), [False, True, False, True])
    assert hook.tried == []


def test_log_write_failure_does_not_stop_the_check(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    monkeypatch.setattr(hc, "LOG_DIR", blocker / "logs")
    assert hc.write_log(T0, False, 502, 30, "HTTP 502") is False
    assert "log write failed" in capsys.readouterr().err


def test_log_write(tmp_path, monkeypatch):
    monkeypatch.setattr(hc, "LOG_DIR", tmp_path)
    assert hc.write_log(T0, True, 200, 308, None) is True
    assert (tmp_path / "2026-12-07.log").read_text().startswith("2026-12-07T14:00:00+09:00\tok\t200\t308")


def test_duty_line(tmp_path, monkeypatch):
    roster = tmp_path / "duty.json"
    roster.write_text('{"2026-12-07": {"duty": "U0ABCDEF12", "backup": "Chaeyeon"}}', encoding="utf-8")
    monkeypatch.setattr(hc, "DUTY_FILE", roster)
    assert "당번 <@U0ABCDEF12> (백업 Chaeyeon)" in hc.duty_line(T0)
    assert "정해져 있지 않아요" in hc.duty_line(T0 + timedelta(days=1))


def test_success_below_the_limit_resets_the_failure_count():
    m = hc.Monitor(Webhook(), fail_limit=2)
    run(m, [False, True])
    assert m.fails == 0 and m.down_since is None
    m.step(T0 + 2 * STEP, False, "HTTP 502")
    assert m.fails == 1


def test_unsent_recovery_then_failure_keeps_the_reminder_schedule():
    # down alert sent at 10:05; "back up" at 10:55 fails to post; down again at 11:00:
    # the hourly reminder is still due at 11:05 (60 minutes after the last alert sent)
    t0 = T0.replace(hour=10)
    hook = Webhook()
    m = hc.Monitor(hook, fail_limit=2, remind=timedelta(minutes=60))
    for i in range(11):                      # 10:00 ... 10:50 failing
        m.step(t0 + i * STEP, False, "HTTP 502")
    assert m.alerted_at == t0 + STEP and len(hook.sent) == 1
    hook.results = [False]                   # the recovery post fails
    m.step(t0 + 11 * STEP, True)             # 10:55
    assert m.recovery is not None
    m.step(t0 + 12 * STEP, False, "HTTP 502")   # 11:00: same outage, 55 min since the alert
    assert m.alerted_at == t0 + STEP and len(hook.sent) == 1
    m.step(t0 + 13 * STEP, False, "HTTP 502")   # 11:05: reminder due
    assert len(hook.sent) == 2 and "아직" in hook.sent[1]
