"""Health check of the public server address (Beta Testing Plan I4).

Every INTERVAL seconds (default 300) it calls GET <URL> (default the address the app uses,
https://team3.swpp-2026-b.snu.ac.kr/health), writes one line per check to
    <LOG_DIR>/YYYY-MM-DD.log        (KST day; time, ok/FAIL, HTTP status, milliseconds, error)
and posts to Slack through an incoming webhook:
    - after FAIL_LIMIT failures in a row (default 2)      -> "server down"
    - every REMIND_MINUTES while it stays down (default 60) -> "still down"
    - on the first success after an alert                  -> "back up", with the downtime
The "down" messages name the member on duty that day (KST) and the backup, read from
DUTY_FILE (default /app/duty.json, the same ConfigMap as this script) at each alert, so the
roster can change without restarting the Pod. Format, one entry per date:
    {"2026-12-07": {"duty": "U0123ABCD", "backup": "U0456EFGH"}, ...}
A value that looks like a Slack member ID (U... or W...) becomes an @mention; any other
text is shown as written. A date without an entry asks whoever sees the alert first.

It runs outside gpu22 (on gpu05) so that it can still report when gpu22 is down as a whole.
Standard library only (python:3.12-slim). The webhook URL comes from the environment
variable SLACK_WEBHOOK_URL (a Kubernetes Secret); it is never written to the log.

    python healthcheck.py            # runs forever
    python healthcheck.py --once     # one check, prints the result (for testing)
    python healthcheck.py --test-slack   # posts one test message to Slack
    python healthcheck.py --show-duty    # prints today's duty line (checks duty.json)

Draft written with Claude (AI). Not part of the app.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
URL = os.environ.get("HEALTH_URL", "https://team3.swpp-2026-b.snu.ac.kr/health")
LOG_DIR = Path(os.environ.get("HEALTH_LOG_DIR", "/data/logs/healthcheck"))
INTERVAL = int(os.environ.get("HEALTH_INTERVAL", "300"))
FAIL_LIMIT = int(os.environ.get("HEALTH_FAIL_LIMIT", "2"))
REMIND_MINUTES = int(os.environ.get("HEALTH_REMIND_MINUTES", "60"))
TIMEOUT = int(os.environ.get("HEALTH_TIMEOUT", "15"))
WEBHOOK = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
DUTY_FILE = Path(os.environ.get("DUTY_FILE", "/app/duty.json"))


def now():
    return datetime.now(KST)


def check():
    """Returns (ok, status, ms, error)."""
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": "rocky-healthcheck"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read(2000)
            ms = round((time.monotonic() - t0) * 1000)
            try:
                ok = json.loads(body).get("ok") is True
            except ValueError:
                ok = False
            return ok, r.status, ms, None if ok else f"unexpected body {body[:80]!r}"
    except urllib.error.HTTPError as e:
        return False, e.code, round((time.monotonic() - t0) * 1000), f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001  timeouts, DNS, connection refused, TLS
        return False, None, round((time.monotonic() - t0) * 1000), f"{type(e).__name__}: {str(e)[:150]}"


def write_log(t, ok, status, ms, error):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    line = f"{t.isoformat(timespec='seconds')}\t{'ok' if ok else 'FAIL'}\t{status or '-'}\t{ms}\t{error or ''}\n"
    with open(LOG_DIR / f"{t:%Y-%m-%d}.log", "a", encoding="utf-8") as fh:
        fh.write(line)
    print(line, end="", flush=True)


def slack(text):
    if not WEBHOOK:
        print(f"(no SLACK_WEBHOOK_URL) would post: {text}", flush=True)
        return False
    data = json.dumps({"text": text}).encode()
    req = urllib.request.Request(WEBHOOK, data=data, headers={"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15):
                return True
        except Exception as e:  # noqa: BLE001
            print(f"slack post failed ({type(e).__name__}), attempt {attempt + 1}", flush=True)
            time.sleep(5)
    return False


def who(value):
    value = str(value or "").strip()
    if len(value) >= 9 and value[0] in "UW" and value.isalnum() and value.isupper():
        return f"<@{value}>"
    return value


def duty_line(t):
    """Who to call for the KST date of t, from DUTY_FILE."""
    try:
        roster = json.loads(DUTY_FILE.read_text(encoding="utf-8"))
        entry = roster.get(f"{t:%Y-%m-%d}") or {}
    except (OSError, ValueError, AttributeError) as e:
        print(f"duty roster not read ({type(e).__name__})", flush=True)
        entry = {}
    duty, backup = who(entry.get("duty")), who(entry.get("backup"))
    if not duty:
        return "오늘은 당번이 정해져 있지 않아요. 먼저 본 사람이 Beta Testing Plan 4.2 순서로 확인하고 채널에 알려 주세요."
    tail = f" (백업 {backup})" if backup else ""
    return f"오늘({t:%m/%d}) 당번 {duty}{tail}: Beta Testing Plan 4.2 순서로 확인해 주세요."


def fmt_minutes(seconds):
    m = int(seconds // 60)
    return f"{m // 60}시간 {m % 60}분" if m >= 60 else f"{m}분"


def main():
    if "--show-duty" in sys.argv:
        print(duty_line(now()))
        return
    if "--test-slack" in sys.argv:
        ok = slack(f":white_check_mark: ROCKY health check 테스트 메시지 ({now():%m/%d %H:%M})")
        print("slack:", "sent" if ok else "not sent")
        return
    if "--once" in sys.argv:
        write_log(now(), *check())
        return

    fails, down_since, alerted_at = 0, None, None
    print(f"healthcheck: {URL} every {INTERVAL}s, alert after {FAIL_LIMIT} failures, "
          f"log {LOG_DIR}, slack {'on' if WEBHOOK else 'OFF'}", flush=True)
    while True:
        t = now()
        ok, status, ms, error = check()
        write_log(t, ok, status, ms, error)
        if ok:
            if alerted_at is not None:
                slack(f":large_green_circle: ROCKY 서버 다시 응답함 ({t:%m/%d %H:%M}). "
                      f"약 {fmt_minutes((t - down_since).total_seconds())} 동안 응답 없었음.")
            fails, down_since, alerted_at = 0, None, None
        else:
            fails += 1
            down_since = down_since or t
            if fails == FAIL_LIMIT:
                slack(f":red_circle: ROCKY 서버 응답 없음: {FAIL_LIMIT}번 연속 실패 "
                      f"({down_since:%m/%d %H:%M}부터). 마지막 오류: {error}\n{duty_line(t)}")
                alerted_at = t
            elif alerted_at is not None and (t - alerted_at) >= timedelta(minutes=REMIND_MINUTES):
                slack(f":red_circle: ROCKY 서버 아직 응답 없음 "
                      f"({fmt_minutes((t - down_since).total_seconds())}째). 마지막 오류: {error}\n{duty_line(t)}")
                alerted_at = t
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
