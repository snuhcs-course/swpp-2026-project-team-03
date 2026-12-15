"""Daily backup of the gpu22 server DB (members, bands, shared scores, beta records).

Runs in its own small Pod (rocky-dbbackup) in the gpu22 workspace, on the node that holds the
volume. Once a day, at BACKUP_HOUR KST (DBBACKUP_HOUR; default 4, a quiet hour), and once right
after the Pod starts if today's backup is missing, it:
  - copies ROCKY_HOME/rocky.db with SQLite's online backup API. The DB runs in WAL mode while the
    API keeps writing, so a plain `cp` could copy a half-written file; the backup API gives one
    consistent copy, including what is still only in the -wal file.
  - checks the copy (PRAGMA integrity_check) and gzip-compresses it to
        /data/backups/rocky-db/rocky-YYYY-MM-DD.db.gz     (KST day of the backup)
    A copy that fails the check is kept as rocky-YYYY-MM-DD.bad.db.gz and not counted as today's
    backup, so the next loop tries again.
  - keeps the newest KEEP_DAYS good backups (DBBACKUP_KEEP_DAYS; default 14, about two weeks, the
    same as the logs) and deletes older ones. It counts backups, not days, so while backups keep
    failing no good backup is deleted. .bad copies are deleted after KEEP_DAYS days.

After FAIL_LIMIT failed tries in a row (DBBACKUP_FAIL_LIMIT; default 3, i.e. about 10 minutes)
the Pod exits with code 1, so a broken backup shows up as restarts / CrashLoopBackOff in
`k22 get pods` and in logkeeper's Pod-status log, not as a Pod that looks fine.

The backups sit on the same volume as the DB: they help when the DB is broken or rows are deleted
by mistake, not when the volume itself is lost. For that, copy one to another machine now and
then (see "Copy off the volume" below).

The DB holds members' emails and password hashes: the backup folder is only on the team volume,
and a deleted account stays in backups until those backups are deleted (about KEEP_DAYS days).

Restore. The backup is unpacked and checked before the live DB is touched, and the old DB and its
-wal/-shm files are moved aside, not deleted:
    # 1. unpack and check; writes rocky.db.restore next to the DB, prints its tables and row counts
    k22 exec rocky-dbbackup -- ls /data/backups/rocky-db
    k22 exec rocky-dbbackup -- python /data/ops/dbbackup.py --prepare-restore rocky-2026-12-07.db.gz
    # 2. only with no jobs active: stop the API (it holds the DB open)
    k22 delete pod rocky-api
    # 3. checks rocky.db.restore again, moves rocky.db* into broken-<time>/, puts the restore in place.
    #    --api-stopped is required, and --swap also asks Kubernetes and refuses while rocky-api exists.
    k22 exec rocky-dbbackup -- python /data/ops/dbbackup.py --swap --api-stopped
    k22 apply -f server/k8s/ws2/api-pod.yaml

Copy off the volume (from a laptop with k22):
    k22 cp rocky-dbbackup:/data/backups/rocky-db/rocky-2026-12-07.db.gz ./rocky-2026-12-07.db.gz

Standard library only (python:3.12-slim). `--once` makes a new backup now, even if today's
already exists (it replaces it), and exits with code 1 if that fails.

Draft written with Claude (AI). Not part of the app.
"""
import gzip
import os
import shutil
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
DB = Path(os.environ.get("ROCKY_HOME", "/data/rocky-unified/app")) / "rocky.db"
OUT = Path(os.environ.get("DBBACKUP_DIR", "/data/backups/rocky-db"))
BACKUP_HOUR = int(os.environ.get("DBBACKUP_HOUR", "4"))
KEEP_DAYS = int(os.environ.get("DBBACKUP_KEEP_DAYS", "14"))
INTERVAL = int(os.environ.get("DBBACKUP_INTERVAL", "300"))
FAIL_LIMIT = int(os.environ.get("DBBACKUP_FAIL_LIMIT", "3"))
RESTORE = DB.with_name("rocky.db.restore")
API_POD = os.environ.get("DBBACKUP_API_POD", "rocky-api")
SA = Path("/var/run/secrets/kubernetes.io/serviceaccount")


def log(msg):
    print(datetime.now(KST).strftime("%m-%d %H:%M:%S"), msg, flush=True)


def backup_path(day: date, bad: bool = False) -> Path:
    return OUT / f"rocky-{day:%Y-%m-%d}{'.bad' if bad else ''}.db.gz"


def file_day(path: Path):
    """'rocky-2026-12-07.db.gz' / 'rocky-2026-12-07.bad.db.gz' -> date, or None for other files."""
    if not path.name.startswith("rocky-"):
        return None
    try:
        return datetime.strptime(path.name[6:16], "%Y-%m-%d").date()
    except ValueError:
        return None


def integrity(conn: sqlite3.Connection) -> str:
    """'ok', or SQLite's first complaint about the copy."""
    return conn.execute("PRAGMA integrity_check").fetchone()[0]


def backup(day: date) -> tuple[Path, int, str]:
    """Copy DB to OUT for `day`. Returns (file written, bytes of the uncompressed copy, check result)."""
    if not DB.is_file():
        raise FileNotFoundError(f"no DB at {DB}")
    OUT.mkdir(parents=True, exist_ok=True)
    raw = OUT / f".rocky-{day:%Y-%m-%d}.db.tmp"
    raw.unlink(missing_ok=True)
    # read-only: the backup Pod never writes to the live DB
    src = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    try:
        dst = sqlite3.connect(str(raw))
        try:
            src.backup(dst)
            check = integrity(dst)
        finally:
            dst.close()
    finally:
        src.close()
    size = raw.stat().st_size
    target = backup_path(day, bad=check != "ok")
    packed = target.with_name(target.name + ".tmp")
    with open(raw, "rb") as fh, gzip.open(packed, "wb") as gz:
        shutil.copyfileobj(fh, gz)
    packed.replace(target)
    raw.unlink()
    return target, size, check


def prune(today: date) -> int:
    """Keep the newest KEEP_DAYS good backups and delete the older ones; delete .bad copies KEEP_DAYS or
    more days old and leftover temporary files. Returns files deleted.

    Good backups are counted, not aged: when backups fail for a while, the last good ones stay."""
    deleted = 0
    if not OUT.is_dir():
        return 0
    good = []
    for path in OUT.iterdir():
        if not path.is_file():
            continue
        if path.name.endswith(".tmp"):
            if time.time() - path.stat().st_mtime > 3600:  # left by a Pod that stopped mid-copy
                path.unlink()
                deleted += 1
            continue
        day = file_day(path)
        if day is None:
            continue
        if path.name.endswith(".bad.db.gz"):
            if (today - day).days >= KEEP_DAYS:
                path.unlink()
                deleted += 1
        else:
            good.append((day, path))
    good.sort(reverse=True)
    for _, path in good[max(KEEP_DAYS, 1):]:
        path.unlink()
        deleted += 1
    return deleted


def due(now: datetime, started: bool) -> bool:
    """Back up when today's good backup is missing and it is BACKUP_HOUR or later, or right after start."""
    if backup_path(now.date()).exists():
        return False
    return started or now.hour >= BACKUP_HOUR


def step(now: datetime, started: bool, force: bool = False):
    """One loop. Returns True when a good backup was made, False when a try failed, None when none was due."""
    if not force and not due(now, started):
        return None
    ok = False
    try:
        target, size, check = backup(now.date())
        if check == "ok":
            log(f"backup: {target.name} ({size / 1e6:.1f} MB before gzip)")
            ok = True
        else:
            log(f"backup: integrity check failed ({check[:200]}); kept as {target.name}, will retry")
    except Exception as e:  # noqa: BLE001  the next loop tries again
        log(f"backup: {type(e).__name__}: {str(e)[:200]}")
    try:
        n = prune(now.date())
        if n:
            log(f"prune: {n} deleted (keep the newest {KEEP_DAYS} good backups)")
    except Exception as e:  # noqa: BLE001
        log(f"prune: {type(e).__name__}: {str(e)[:200]}")
    return ok


def unpack_checked(src: Path, dest: Path) -> dict:
    """Unpack backup `src` to `dest` and check it. Returns {table: rows}; raises (and removes dest) if bad."""
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        with gzip.open(src, "rb") as gz, open(tmp, "wb") as fh:
            shutil.copyfileobj(gz, fh)
        conn = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        try:
            check = integrity(conn)
            if check != "ok":
                raise ValueError(f"integrity check failed: {check[:200]}")
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            if not tables:
                raise ValueError("the backup has no tables")
            counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
        finally:
            conn.close()
        tmp.replace(dest)
        return counts
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def prepare_restore(name: str) -> dict:
    """Unpack OUT/name (or a path) into RESTORE next to the DB, checked. The live DB is not touched."""
    src = Path(name) if "/" in name else OUT / name
    if not src.is_file():
        raise FileNotFoundError(f"no backup {src}")
    RESTORE.unlink(missing_ok=True)
    return unpack_checked(src, RESTORE)


def api_pod_exists():
    """True/False from the Kubernetes API with the Pod's service account; None when it can't be asked."""
    import ssl
    import urllib.error
    import urllib.request
    try:
        ns = (SA / "namespace").read_text().strip()
        token = (SA / "token").read_text().strip()
        ctx = ssl.create_default_context(cafile=str(SA / "ca.crt"))
        req = urllib.request.Request(f"https://kubernetes.default.svc/api/v1/namespaces/{ns}/pods/{API_POD}",
                                     headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, context=ctx, timeout=20):
            return True
    except urllib.error.HTTPError as e:
        return False if e.code == 404 else None
    except Exception:  # noqa: BLE001  not in a Pod, or no API access
        return None


def swap(now: datetime) -> Path:
    """Put RESTORE in place of the DB. Run only while the API is stopped. Returns the folder the old DB went to."""
    if not RESTORE.is_file():
        raise FileNotFoundError(f"no {RESTORE.name}: run --prepare-restore first")
    conn = sqlite3.connect(f"file:{RESTORE}?mode=ro", uri=True)
    try:
        check = integrity(conn)
    finally:
        conn.close()
    if check != "ok":
        raise ValueError(f"{RESTORE.name} failed the integrity check: {check[:200]}")
    aside = DB.parent / f"broken-{now:%Y%m%d-%H%M%S}"
    aside.mkdir()
    for suffix in ("", "-wal", "-shm"):
        old = DB.with_name(DB.name + suffix)
        if old.exists():
            old.rename(aside / old.name)
    RESTORE.rename(DB)
    return aside


def main():
    args = sys.argv[1:]
    if "--prepare-restore" in args:
        name = args[args.index("--prepare-restore") + 1]
        counts = prepare_restore(name)
        print(f"ok: {RESTORE} is ready (the live DB is untouched)")
        for table, rows in counts.items():
            print(f"  {table}: {rows} rows")
        print("next: stop the API (k22 delete pod rocky-api), then run --swap")
        return
    if "--swap" in args:
        if "--api-stopped" not in args:
            sys.exit("--swap replaces the live DB: stop the API first (k22 delete pod rocky-api), "
                     "then run --swap --api-stopped")
        running = api_pod_exists()
        if running:
            sys.exit(f"Pod {API_POD} still exists: the API would keep writing to the moved DB. "
                     f"k22 delete pod {API_POD}, wait until it is gone, then run --swap --api-stopped again")
        if running is None:
            print(f"warning: could not ask Kubernetes whether {API_POD} is stopped; going on because of --api-stopped")
        aside = swap(datetime.now(KST))
        print(f"ok: restored {DB}; the old DB files are in {aside}")
        print("next: k22 apply -f server/k8s/ws2/api-pod.yaml")
        return
    if "--once" in args:
        sys.exit(0 if step(datetime.now(KST), started=True, force=True) else 1)
    log(f"dbbackup: {DB} -> {OUT}, daily from {BACKUP_HOUR:02d}:00 KST, "
        f"keep the newest {KEEP_DAYS} good backups, exit after {FAIL_LIMIT} failures in a row")
    started = True
    failures = 0
    while True:
        result = step(datetime.now(KST), started)
        started = False
        if result is True:
            failures = 0
        elif result is False:
            failures += 1
            if failures >= FAIL_LIMIT:
                log(f"backup failed {failures} times in a row: exiting so the Pod shows the failure")
                sys.exit(1)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
