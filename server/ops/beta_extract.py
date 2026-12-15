"""Beta data extraction (Beta Testing Plan I9).

Copies the rows of one period from the server DB (rocky.db) into CSV files for analysis.
Accounts appear only as their number (users.id): no email, nickname, password, photo,
session token, invite code, song title or bug-report contact is written. Rating comments and
bug-report text are kept: they are the testers' feedback on score quality and on problems
(reported outside the team only as summarized themes, Beta Testing Plan 3.6).

Run inside the rocky-api Pod (python:3.12-slim, standard library only):

    python beta_extract.py --since 2026-11-30 --until 2026-11-30 --out /tmp/alpha-1130
    python beta_extract.py --since 2026-12-07 --until 2026-12-11 --out /tmp/beta

--since / --until are dates in KST, both days included. The live DB is not changed:
the script reads an in-memory copy made with SQLite's backup API (nothing is written to disk
except the CSV files).

Tables missing from an older DB are skipped and noted in manifest.json (app_events for I5 and
request_log for I8 exist from the server with telemetry.py on). New columns (for example I2 audio length, I6 stage times) are exported
automatically unless their name is on the DROP list below.

Draft written with Claude (AI). Not part of the app.
"""
import argparse
import csv
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
DEFAULT_DB = Path(os.environ.get("ROCKY_HOME", "/data/rocky-unified/app")) / "rocky.db"

# table -> (time column used for the period, unit of that column)
# experiment_jobs uses time.time() (seconds); the account tables use now_ms() (milliseconds).
TABLES = {
    "experiment_jobs": ("created_at", "s"),
    "ratings": ("rated_at", "ms"),
    "works": ("saved_at", "ms"),
    "users": (None, None),            # every account; filter by analysis scope later
    "band_members": ("joined_at", "ms"),
    "bug_reports": ("created_at", "ms"),  # I10 (#67)
    "app_events": ("created_at", "ms"),   # I5: server time; the phone's clock is client_at
    "request_log": ("created_at", "ms"),  # I8: route template, status, duration_ms
}

# Columns never written (personal data, secrets, song titles).
DROP = {
    "users": {"email", "password_hash", "nickname", "photo_at"},
    "ratings": {"title"},
    "works": {"title"},
    "bug_reports": {"contact"},
    "*": {"email", "nickname", "password_hash", "token", "token_hash", "device_hash",
          "invite_code", "title", "name"},
}
# Renamed so every file calls the account column user_id.
RENAME = {"users": {"id": "user_id"}, "ratings": {"rater": "user_id"}}
# Exported instead of a dropped column: whether the tester left a contact, not the contact itself.
COMPUTED = {"bug_reports": [("contact", "contact != ''", "has_contact")]}


def kst_range(since: str, until: str) -> tuple[float, float]:
    start = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=KST)
    end = datetime.strptime(until, "%Y-%m-%d").replace(tzinfo=KST) + timedelta(days=1)
    if end <= start:
        sys.exit("--until is before --since")
    return start.timestamp(), end.timestamp()


def snapshot(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        sys.exit(f"no DB at {db_path}")
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dst = sqlite3.connect(":memory:")  # no copy of emails or password hashes on disk
    src.backup(dst)
    src.close()
    dst.row_factory = sqlite3.Row
    return dst


def columns(db, table):
    return [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]


def guess_unit(db, table, col):
    v = db.execute(f"SELECT MAX({col}) FROM {table}").fetchone()[0]
    return "ms" if v is not None and v > 1e11 else "s"


def export(db, table, start, end, out: Path) -> dict:
    have = columns(db, table)
    if not have:
        return {"table": table, "status": "missing"}
    drop = DROP.get(table, set()) | DROP["*"]
    keep = [c for c in have if c not in drop]
    time_col, unit = TABLES[table]
    where, args = "", ()
    if time_col and time_col in have:
        unit = unit or guess_unit(db, table, time_col)
        k = 1000 if unit == "ms" else 1
        where, args = f" WHERE {time_col} >= ? AND {time_col} < ?", (start * k, end * k)
    elif time_col:
        return {"table": table, "status": f"no {time_col} column", "columns": have}
    extra = [(expr, name) for col, expr, name in COMPUTED.get(table, []) if col in have]
    select = keep + [f"{expr} AS {name}" for expr, name in extra]
    rows = db.execute(f"SELECT {', '.join(select)} FROM {table}{where} ORDER BY 1", args).fetchall()
    names = [RENAME.get(table, {}).get(c, c) for c in keep] + [name for _, name in extra]
    with open(out / f"{table}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(names)
        w.writerows(tuple(r) for r in rows)
    return {"table": table, "status": "ok", "rows": len(rows), "columns": names,
            "dropped": sorted(set(have) - set(keep)), "period_column": time_col, "unit": unit}


def check_jobs(db, start, end) -> dict:
    """Alpha rehearsal checklist 1: one job row per song with I1, I2, I6 filled."""
    have = set(columns(db, "experiment_jobs"))
    rows = db.execute("SELECT * FROM experiment_jobs WHERE created_at >= ? AND created_at < ?",
                      (start, end)).fetchall()
    report = {"jobs": len(rows),
              "by_state": {}, "missing_user_id": None, "missing_mode": None,
              "I2_audio_column": sorted(c for c in have if "audio" in c or "duration" in c),
              "I6_stage_columns": sorted(c for c in have if "stage" in c)}
    for r in rows:
        report["by_state"][r["state"]] = report["by_state"].get(r["state"], 0) + 1
    if "user_id" in have:
        report["missing_user_id"] = sum(r["user_id"] is None for r in rows)
    if "mode" in have:
        report["missing_mode"] = sum(r["mode"] is None for r in rows)
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--since", required=True, help="first day, KST, YYYY-MM-DD")
    ap.add_argument("--until", required=True, help="last day, KST, YYYY-MM-DD (included)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    a = ap.parse_args()

    start, end = kst_range(a.since, a.until)
    a.out.mkdir(parents=True, exist_ok=True)
    db = snapshot(a.db)
    results = [export(db, t, start, end, a.out) for t in TABLES]
    check = check_jobs(db, start, end)
    manifest = {"db": str(a.db), "since_kst": a.since, "until_kst": a.until,
                "generated_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
                "tables": results, "jobs_check": check}
    (a.out / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))

    for r in results:
        print(f"{r['table']:16} {r['status']:10} {r.get('rows', '')}")
    print("jobs_check:", json.dumps(check, ensure_ascii=False))


if __name__ == "__main__":
    main()
