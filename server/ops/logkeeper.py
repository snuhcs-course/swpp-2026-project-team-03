"""Keeps the gpu22 server log and Kubernetes events on the volume (Beta Testing Plan I3).

Runs in its own small Pod (rocky-logkeeper) in the gpu22 workspace and, every INTERVAL seconds
(LOGKEEPER_INTERVAL; the Pod manifest sets 60):
  - reads the rocky-api log since the last saved line and appends it to
        /data/logs/rocky-api/YYYY-MM-DD.log         (kubectl logs --timestamps format)
    Query-string values are replaced with *** before saving (sign-up checks such as
    GET /auth/taken?email=... would otherwise put emails and nicknames in the log).
  - lists the Pods and, when a Pod's status changes or the Pod disappears, appends one line to
        /data/logs/pods/YYYY-MM-DD.jsonl            (phase, waiting/terminated reason, exit code,
                                                     OOMKilled, scheduling messages, restarts)
    This needs only "list pods", so it still works where events cannot be read (HTTP 403).
  - if the service account may list events, also appends new events to
        /data/logs/k8s-events/YYYY-MM-DD.jsonl
    On gpu22 it may not (HTTP 403), so this step is skipped there after the first try.

A Pod's log and status exist only while the Pod exists, so they are polled every minute.

Retention (team decision 11/29: option D, N = 14): once a day, files of earlier KST days are
gzip-compressed (YYYY-MM-DD.log.gz / .jsonl.gz) and files 14 or more days old are deleted
(LOGKEEPER_KEEP_DAYS). A line that arrives late for a compressed day is appended to its .gz
(gzip allows several members in one file; zcat and gunzip read them as one).

Standard library only (python:3.12-slim). Talks to the Kubernetes API with the Pod's own
service account. Needs: list pods, get pods/log; list events is used when allowed. The first loop prints
whether each read worked.

Draft written with Claude (AI). Not part of the app.
"""
import gzip
import json
import os
import re
import shutil
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
SA = Path("/var/run/secrets/kubernetes.io/serviceaccount")
API = "https://kubernetes.default.svc"
ROOT = Path(os.environ.get("LOGKEEPER_DIR", "/data/logs"))
POD = os.environ.get("LOGKEEPER_POD", "rocky-api")
INTERVAL = int(os.environ.get("LOGKEEPER_INTERVAL", "300"))
KEEP_DAYS = int(os.environ.get("LOGKEEPER_KEEP_DAYS", "14"))
LOG_SUBDIRS = ("rocky-api", "pods", "k8s-events")
STATE = ROOT / ".logkeeper-state.json"
# "?email=a@b.c&x=1" -> "?email=***&x=***": keep the parameter name, drop the value
QUERY_VALUE = re.compile(r"([?&][^=\s&\"]+)=[^&\s\"]*")


def mask_query(line: str) -> str:
    return QUERY_VALUE.sub(r"\1=***", line)


def log(msg):
    print(datetime.now(KST).strftime("%m-%d %H:%M:%S"), msg, flush=True)


class Kube:
    def __init__(self):
        self.ns = (SA / "namespace").read_text().strip()
        self.token = (SA / "token").read_text().strip()
        self.ctx = ssl.create_default_context(cafile=str(SA / "ca.crt"))

    def get(self, path, query=None):
        url = f"{API}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.token}"})
        with urllib.request.urlopen(req, context=self.ctx, timeout=60) as r:
            return r.read()


def kst_day(iso):
    """'2026-11-30T05:01:02Z' or with fractions -> '2026-11-30' in KST."""
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        t = datetime.now(timezone.utc)
    return t.astimezone(KST).strftime("%Y-%m-%d")


def append(path: Path, lines):
    if not lines:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    packed = path.with_name(path.name + ".gz")
    if packed.exists():  # that day is already compressed: add a gzip member
        with gzip.open(packed, "at", encoding="utf-8") as fh:
            fh.writelines(lines)
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.writelines(lines)


def file_day(path: Path):
    """'2026-12-07.log' / '2026-12-07.jsonl.gz' -> date, or None for other files."""
    try:
        return datetime.strptime(path.name[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def housekeeping(today=None) -> tuple[int, int]:
    """Compress files of earlier days; delete files KEEP_DAYS or more days old. Returns (zipped, deleted)."""
    today = today or datetime.now(KST).date()
    zipped = deleted = 0
    for sub in LOG_SUBDIRS:
        folder = ROOT / sub
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            day = file_day(path)
            if day is None or not path.is_file() or path.name.endswith(".tmp"):
                continue
            if (today - day).days >= KEEP_DAYS:
                path.unlink()
                deleted += 1
            elif day < today and path.suffix != ".gz":
                packed = path.with_name(path.name + ".gz")
                tmp = path.with_name(path.name + ".gz.tmp")
                with open(path, "rb") as src, gzip.open(tmp, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if packed.exists():  # late lines were added to the .gz meanwhile: keep both
                    with open(packed, "ab") as dst, open(tmp, "rb") as src:
                        shutil.copyfileobj(src, dst)
                    tmp.unlink()
                else:
                    tmp.replace(packed)
                path.unlink()
                zipped += 1
    return zipped, deleted


def load_state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {"events": {}, "log_since": None, "pods": {}}


def save_state(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE)


def keep_events(kube, state):
    items = json.loads(kube.get(f"/api/v1/namespaces/{kube.ns}/events"))["items"]
    seen = state["events"]
    by_day = {}
    now = time.time()
    for e in items:
        uid = e["metadata"]["uid"]
        count = e.get("count") or 1
        if seen.get(uid, [0])[0] >= count:
            continue
        when = (e.get("lastTimestamp") or e.get("eventTime")
                or e["metadata"].get("creationTimestamp"))
        obj = e.get("involvedObject", {})
        row = {"time": when, "first": e.get("firstTimestamp"), "count": count,
               "type": e.get("type"), "reason": e.get("reason"),
               "kind": obj.get("kind"), "name": obj.get("name"), "message": e.get("message")}
        by_day.setdefault(kst_day(when), []).append(json.dumps(row, ensure_ascii=False) + "\n")
        seen[uid] = [count, now]
    for day, lines in by_day.items():
        append(ROOT / "k8s-events" / f"{day}.jsonl", lines)
    # forget events Kubernetes no longer keeps (older than 3 hours here)
    state["events"] = {u: v for u, v in seen.items() if now - v[1] < 3 * 3600}
    return sum(len(v) for v in by_day.values())


def pod_status(p):
    st = p.get("status", {})
    conds = [{"type": c.get("type"), "reason": c.get("reason"), "message": c.get("message")}
             for c in st.get("conditions", []) if c.get("status") != "True"]
    containers = []
    for c in st.get("containerStatuses", []) or []:
        state = c.get("state", {})
        kind = next(iter(state), None)
        detail = state.get(kind, {}) if kind else {}
        containers.append({"name": c.get("name"), "state": kind, "reason": detail.get("reason"),
                           "exit_code": detail.get("exitCode"), "message": (detail.get("message") or "")[:300],
                           "started": detail.get("startedAt"), "finished": detail.get("finishedAt"),
                           "restarts": c.get("restartCount", 0)})
    return {"phase": st.get("phase"), "reason": st.get("reason"), "message": st.get("message"),
            "node": p.get("spec", {}).get("nodeName"), "start": st.get("startTime"),
            "conditions": conds, "containers": containers}


def keep_pods(kube, state):
    items = json.loads(kube.get(f"/api/v1/namespaces/{kube.ns}/pods"))["items"]
    known = state.setdefault("pods", {})
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    day = kst_day(now_iso)
    lines, present = [], set()
    for p in items:
        name = p["metadata"]["name"]
        uid = p["metadata"]["uid"]
        present.add(uid)
        status = pod_status(p)
        sig = json.dumps(status, sort_keys=True)
        if known.get(uid, {}).get("sig") == sig:
            continue
        known[uid] = {"name": name, "sig": sig}
        lines.append(json.dumps({"time": now_iso, "pod": name, **status}, ensure_ascii=False) + "\n")
    for uid in [u for u in known if u not in present]:
        lines.append(json.dumps({"time": now_iso, "pod": known[uid]["name"], "phase": "Gone"}) + "\n")
        del known[uid]
    append(ROOT / "pods" / f"{day}.jsonl", lines)
    return len(lines)


def keep_log(kube, state):
    query = {"timestamps": "true"}
    if state["log_since"]:
        query["sinceTime"] = state["log_since"]
    else:
        query["sinceSeconds"] = str(INTERVAL * 2)
    text = kube.get(f"/api/v1/namespaces/{kube.ns}/pods/{POD}/log", query).decode("utf-8", "replace")
    last = state["log_since"]
    by_day = {}
    for line in text.splitlines(keepends=True):
        ts = line.split(" ", 1)[0]
        # sinceTime is inclusive and only to the second: skip lines already written
        if last and ts <= last:
            continue
        line = mask_query(line)
        by_day.setdefault(kst_day(ts), []).append(line if line.endswith("\n") else line + "\n")
        last = ts
    for day, lines in by_day.items():
        append(ROOT / "rocky-api" / f"{day}.log", lines)
    if last:
        state["log_since"] = last
    return sum(len(v) for v in by_day.values())


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    kube = Kube()
    state = load_state()
    log(f"logkeeper: namespace {kube.ns}, pod {POD}, every {INTERVAL}s, into {ROOT}")
    first = True
    forbidden = set()
    while True:
        today = datetime.now(KST).strftime("%Y-%m-%d")
        if state.get("housekeeping_day") != today:
            try:
                zipped, deleted = housekeeping()
                log(f"housekeeping: {zipped} compressed, {deleted} deleted (keep {KEEP_DAYS} days)")
                state["housekeeping_day"] = today
            except Exception as e:  # noqa: BLE001  try again on the next loop
                log(f"housekeeping: {type(e).__name__}: {str(e)[:200]}")
        for name, step in (("events", keep_events), ("pods", keep_pods), ("rocky-api log", keep_log)):
            if name in forbidden:
                continue
            try:
                n = step(kube, state)
                if first or n:
                    log(f"{name}: {n} new")
            except urllib.error.HTTPError as e:
                # 403: this service account may not read it, so stop trying; 404: Pod not there now
                log(f"{name}: HTTP {e.code} {e.reason}" + (" (skipped from now on)" if e.code == 403 else ""))
                if e.code == 403:
                    forbidden.add(name)
            except Exception as e:  # noqa: BLE001  keep running; the next loop tries again
                log(f"{name}: {type(e).__name__}: {str(e)[:200]}")
        save_state(state)
        first = False
        if "--once" in sys.argv:
            return
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
