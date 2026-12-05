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


def test_prune_keeps_the_newest_good_backups(tmp_path, monkeypatch):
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
    good = [n for n in names if n.endswith(".db.gz")]
    assert len(good) == 14 and good[-1] == "rocky-2026-12-07.db.gz"
    assert "notes.txt" in names and fresh.name in names and stale.name not in names


def test_weeks_of_failures_keep_the_last_good_backups(tmp_path, monkeypatch):
    """Backups stopped working on 11/20; three weeks later the last good ones are still there."""
    monkeypatch.setattr(bk, "OUT", tmp_path)
    monkeypatch.setattr(bk, "KEEP_DAYS", 14)
    last_good = date(2026, 11, 20)
    for d in range(3):
        (tmp_path / f"rocky-{last_good - timedelta(days=d):%Y-%m-%d}.db.gz").write_bytes(b"x")
    for d in range(21):  # a failed copy every day since
        (tmp_path / f"rocky-{last_good + timedelta(days=d + 1):%Y-%m-%d}.bad.db.gz").write_bytes(b"x")
    bk.prune(last_good + timedelta(days=21))
    names = {p.name for p in tmp_path.iterdir()}
    assert {"rocky-2026-11-18.db.gz", "rocky-2026-11-19.db.gz", "rocky-2026-11-20.db.gz"} <= names
    assert len([n for n in names if n.endswith(".bad.db.gz")]) == 14  # old failed copies do go


def test_main_exits_after_repeated_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(bk, "DB", tmp_path / "gone" / "rocky.db")
    monkeypatch.setattr(bk, "OUT", tmp_path / "backups")
    monkeypatch.setattr(bk, "FAIL_LIMIT", 3)
    monkeypatch.setattr(bk, "INTERVAL", 0)
    monkeypatch.setattr(bk.sys, "argv", ["dbbackup.py"])
    monkeypatch.setattr(bk, "datetime", type("D", (datetime,), {
        "now": staticmethod(lambda tz=None: datetime(2026, 12, 7, 5, 0, tzinfo=KST))}))
    with pytest.raises(SystemExit) as e:
        bk.main()
    assert e.value.code == 1


def test_once_replaces_todays_backup(db, monkeypatch):
    now = datetime(2026, 12, 7, 15, 0, tzinfo=KST)
    assert bk.step(now, started=False) is True
    db.execute("INSERT INTO users (email) VALUES ('late@x')")
    assert bk.step(now, started=False) is None  # the loop: today's backup exists
    assert bk.step(now, started=False, force=True) is True  # --once: a new one anyway
    raw = gzip.decompress(bk.backup_path(now.date()).read_bytes())
    path = bk.OUT / "check.db"
    path.write_bytes(raw)
    assert sqlite3.connect(str(path)).execute("SELECT COUNT(*) FROM users").fetchone()[0] == 51


@pytest.fixture
def restore_env(db, monkeypatch):
    monkeypatch.setattr(bk, "RESTORE", bk.DB.with_name("rocky.db.restore"))
    bk.backup(DAY)
    db.execute("DELETE FROM users")  # the mistake to undo
    return db


def test_restore_unpacks_and_checks_before_touching_the_db(restore_env):
    counts = bk.prepare_restore("rocky-2026-12-07.db.gz")
    assert counts == {"users": 50}
    assert bk.RESTORE.is_file()
    live = sqlite3.connect(str(bk.DB))
    assert live.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0  # untouched until --swap


def test_restore_with_a_wrong_or_broken_file_leaves_the_db_alone(restore_env):
    with pytest.raises(FileNotFoundError):
        bk.prepare_restore("rocky-2026-12-31.db.gz")  # date not changed / no such backup
    broken = bk.OUT / "rocky-2026-12-06.db.gz"
    broken.write_bytes(b"not gzip")
    with pytest.raises(Exception):
        bk.prepare_restore(broken.name)
    assert not bk.RESTORE.exists()
    assert not any(p.name.endswith(".tmp") for p in bk.DB.parent.iterdir())
    with pytest.raises(FileNotFoundError):
        bk.swap(datetime(2026, 12, 7, 12, 0, tzinfo=KST))  # nothing prepared: the DB stays
    assert bk.DB.is_file()


def test_swap_puts_the_backup_in_place_and_keeps_the_old_files(restore_env):
    restore_env.close()  # the API is stopped before --swap
    bk.prepare_restore("rocky-2026-12-07.db.gz")
    aside = bk.swap(datetime(2026, 12, 7, 12, 0, tzinfo=KST))
    assert sqlite3.connect(str(bk.DB)).execute("SELECT COUNT(*) FROM users").fetchone()[0] == 50
    assert (aside / "rocky.db").is_file() and not bk.RESTORE.exists()


def test_swap_needs_the_api_stopped(restore_env, monkeypatch):
    bk.prepare_restore("rocky-2026-12-07.db.gz")
    monkeypatch.setattr(bk.sys, "argv", ["dbbackup.py", "--swap"])
    with pytest.raises(SystemExit) as e:
        bk.main()
    assert "--api-stopped" in str(e.value.code)
    monkeypatch.setattr(bk.sys, "argv", ["dbbackup.py", "--swap", "--api-stopped"])
    monkeypatch.setattr(bk, "api_pod_exists", lambda: True)
    with pytest.raises(SystemExit) as e:
        bk.main()
    assert "still exists" in str(e.value.code)
    assert bk.RESTORE.is_file()  # nothing moved
    assert not any(p.name.startswith("broken-") for p in bk.DB.parent.iterdir())


def test_backup_opens_the_live_db_read_only(db, monkeypatch):
    opened = []
    real = bk.sqlite3.connect
    monkeypatch.setattr(bk.sqlite3, "connect", lambda path, *a, **k: opened.append(str(path)) or real(path, *a, **k))
    bk.backup(DAY)
    assert opened[0] == f"file:{bk.DB}?mode=ro"
