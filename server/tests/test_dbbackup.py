"""DB backup (server/ops/dbbackup.py): consistent copy under WAL, schedule and retention."""
import gzip
import importlib.util
import os
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "dbbackup", Path(__file__).resolve().parents[1] / "ops" / "dbbackup.py")
bk = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bk)

KST = timezone(timedelta(hours=9))
DAY = date(2026, 12, 7)


@pytest.fixture
def db(tmp_path, monkeypatch):
    """A live WAL-mode DB with rows still only in the -wal file, held open like the API does."""
    path = tmp_path / "app" / "rocky.db"
    path.parent.mkdir()
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA wal_autocheckpoint = 0")
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)")
    conn.executemany("INSERT INTO users (email) VALUES (?)", [(f"u{i}@x",) for i in range(50)])
    monkeypatch.setattr(bk, "DB", path)
    monkeypatch.setattr(bk, "OUT", tmp_path / "backups")
    yield conn
    conn.close()


def read_backup(path: Path, tmp_path: Path) -> sqlite3.Connection:
    plain = tmp_path / "restored.db"
    plain.write_bytes(gzip.decompress(path.read_bytes()))
    return sqlite3.connect(str(plain))


def test_backup_copies_rows_still_in_the_wal(db, tmp_path):
    assert Path(str(bk.DB) + "-wal").stat().st_size > 0  # nothing checkpointed yet
    target, size, check = bk.backup(DAY)
    assert check == "ok" and size > 0
    assert target == bk.OUT / "rocky-2026-12-07.db.gz"
    assert read_backup(target, tmp_path).execute("SELECT COUNT(*) FROM users").fetchone()[0] == 50
    assert [p.name for p in bk.OUT.iterdir()] == ["rocky-2026-12-07.db.gz"]  # no .tmp left


def test_a_failed_check_is_kept_aside_and_retried(db, monkeypatch):
    monkeypatch.setattr(bk, "integrity", lambda conn: "row 3 missing from index")
    now = datetime(2026, 12, 7, 5, 0, tzinfo=KST)
    bk.step(now, started=False)
    assert (bk.OUT / "rocky-2026-12-07.bad.db.gz").exists()
    assert not bk.backup_path(now.date()).exists()
    assert bk.due(now, started=False)  # no good backup for today yet: the next loop tries again


def test_schedule(db):
    early = datetime(2026, 12, 7, 3, 59, tzinfo=KST)
    assert not bk.due(early, started=False)
    assert bk.due(early, started=True)  # a fresh Pod backs up right away
    later = datetime(2026, 12, 7, 4, 0, tzinfo=KST)
    assert bk.due(later, started=False)
    bk.step(later, started=False)
    assert not bk.due(later + timedelta(hours=5), started=True)  # once a day
    assert bk.due(datetime(2026, 12, 8, 4, 0, tzinfo=KST), started=False)


def test_missing_db_does_not_stop_the_loop(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bk, "DB", tmp_path / "nope" / "rocky.db")
    monkeypatch.setattr(bk, "OUT", tmp_path / "backups")
    bk.step(datetime(2026, 12, 7, 4, 0, tzinfo=KST), started=False)
    assert "FileNotFoundError" in capsys.readouterr().out
    assert not (tmp_path / "nope").exists()  # never creates an empty DB


def test_prune_keeps_the_last_days(tmp_path, monkeypatch):
    monkeypatch.setattr(bk, "OUT", tmp_path)
    monkeypatch.setattr(bk, "KEEP_DAYS", 14)
    for d in range(20):
        (tmp_path / f"rocky-{DAY - timedelta(days=d):%Y-%m-%d}.db.gz").write_bytes(b"x")
    (tmp_path / f"rocky-{DAY - timedelta(days=30):%Y-%m-%d}.bad.db.gz").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("keep me")
    stale = tmp_path / ".rocky-2026-12-01.db.tmp"
    stale.write_bytes(b"x")
    os.utime(stale, (time.time() - 7200, time.time() - 7200))
    fresh = tmp_path / ".rocky-2026-12-07.db.tmp"
    fresh.write_bytes(b"x")
    assert bk.prune(DAY) == 6 + 1 + 1
    names = sorted(p.name for p in tmp_path.iterdir())
    assert len([n for n in names if n.endswith(".db.gz")]) == 14
    assert "notes.txt" in names and fresh.name in names and stale.name not in names
