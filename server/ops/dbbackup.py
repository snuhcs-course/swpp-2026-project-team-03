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
  - deletes backups KEEP_DAYS or more days old (DBBACKUP_KEEP_DAYS; default 14, the same as the logs).

The backups sit on the same volume as the DB: they help when the DB is broken or rows are deleted
by mistake, not when the volume itself is lost. For that, copy one to another machine now and
then (see "Copy off the volume" below).

The DB holds members' emails and password hashes: the backup folder is only on the team volume,
and backups of deleted accounts disappear with the backup after KEEP_DAYS days.

Restore (only with no jobs active; the API holds the DB open, so stop it first). The old DB and
its -wal/-shm files are moved aside, not deleted:
    k22 delete pod rocky-api
    k22 exec rocky-dbbackup -- sh -c 'cd /data/rocky-unified/app && mkdir -p broken &&
        mv rocky.db* broken/ && gunzip -c /data/backups/rocky-db/rocky-2026-12-07.db.gz > rocky.db'
    k22 apply -f server/k8s/ws2/api-pod.yaml

Copy off the volume (from a laptop with k22):
    k22 cp rocky-dbbackup:/data/backups/rocky-db/rocky-2026-12-07.db.gz ./rocky-2026-12-07.db.gz

Standard library only (python:3.12-slim). `--once` makes one backup now and exits.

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
    src = sqlite3.connect(str(DB), timeout=30)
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
    """Delete backups KEEP_DAYS or more days old, and leftover temporary files. Returns files deleted."""
    deleted = 0
    if not OUT.is_dir():
        return 0
    for path in OUT.iterdir():
        if not path.is_file():
            continue
        if path.name.endswith(".tmp"):
            if time.time() - path.stat().st_mtime > 3600:  # left by a Pod that stopped mid-copy
                path.unlink()
                deleted += 1
            continue
        day = file_day(path)
        if day is not None and (today - day).days >= KEEP_DAYS:
            path.unlink()
            deleted += 1
    return deleted


def due(now: datetime, started: bool) -> bool:
    """Back up when today's good backup is missing and it is BACKUP_HOUR or later, or right after start."""
    if backup_path(now.date()).exists():
        return False
    return started or now.hour >= BACKUP_HOUR


def step(now: datetime, started: bool) -> None:
    if not due(now, started):
        return
    try:
        target, size, check = backup(now.date())
        if check == "ok":
            log(f"backup: {target.name} ({size / 1e6:.1f} MB before gzip)")
        else:
            log(f"backup: integrity check failed ({check[:200]}); kept as {target.name}, will retry")
    except Exception as e:  # noqa: BLE001  keep running; the next loop tries again
        log(f"backup: {type(e).__name__}: {str(e)[:200]}")
    try:
        n = prune(now.date())
        if n:
            log(f"prune: {n} deleted (keep {KEEP_DAYS} days)")
    except Exception as e:  # noqa: BLE001
        log(f"prune: {type(e).__name__}: {str(e)[:200]}")


def main():
    log(f"dbbackup: {DB} -> {OUT}, daily from {BACKUP_HOUR:02d}:00 KST, keep {KEEP_DAYS} days")
    started = True
    while True:
        step(datetime.now(KST), started)
        started = False
        if "--once" in sys.argv:
            return
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
