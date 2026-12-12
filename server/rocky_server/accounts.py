"""Members, bands and shared scores in one SQLite file (ROCKY_HOME/rocky.db).

The app used to keep these on each phone, so two phones could not be in the same band.
The tables match the app's old local ones (UserDatabase, BandDatabase); band members and
shared scores read nicknames from `users`, so a nickname change shows everywhere at once.

Passwords are hashed with PBKDF2-HMAC-SHA256 in the app's format
("pbkdf2-sha256$<iterations>$<salt b64>$<hash b64>"). A login gets a random token; only its
SHA-256 is stored.

One phone per account: while the account is logged in on another phone that used the server within
SESSION_IDLE_DAYS, a login gets 409 (field "session") with a warning. The app shows it and, if the
member confirms, logs in again with force=true: the other phone's session ends (its next call gets 401
"login required", it logs out and cancels its running songs). The phone sends a device id (Android
ANDROID_ID); a login from the same phone needs no warning. Sessions from apps that sent no device id
never trigger the warning.

Each member's library (보관함) lives in `works`, so the same scores appear on any phone they log in to.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import os
import time
from dataclasses import dataclass
from pathlib import Path

INSTRUMENTS = ("piano", "drums", "bass", "guitar", "vocal")  # app order
BAND_PARTS = ("piano", "drums", "bass", "guitar", "guitar2", "vocal")
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
CODE_LENGTH = 6
NAME_MAX = 20
MEMBERS_MAX = 8  # a band (owner included) has at most this many members
OLD_DEMO_CODE = "BAND33"  # the removed demo band; see Accounts._remove_old_demo
ITERATIONS = 120_000
EMAIL_CODE_TTL_MS = 10 * 60_000      # an emailed code works this long
EMAIL_CODE_RESEND_MS = 60_000        # wait this long before asking for another code
EMAIL_CODE_MAX_TRIES = 5             # wrong codes before a new one is needed
EMAIL_CODES_PER_HOUR = 5             # codes one address can get in an hour
EMAIL_PURPOSES = ("signup", "reset")
# A phone that has not called the server for this long no longer keeps the account from logging in elsewhere.
SESSION_IDLE_DAYS = float(os.environ.get("ROCKY_SESSION_IDLE_DAYS", "14"))
SEEN_EVERY_MS = 60_000  # last_seen_at is written at most this often per session
JOB_ID_RE = re.compile(r"[0-9a-f]{12}")

# Same rules as the app's SignUpValidator.
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
# 초성만 쓴 닉네임(예: ㅊㅇ)도 허용 (12/5).
NICK_RE = re.compile(r"^[가-힣ㄱ-ㅎA-Za-z0-9_]{2,12}$")


class AccountError(Exception):
    """A request the rules do not allow. `status` is the HTTP code, `field` the form field."""

    def __init__(self, status: int, message: str, field: str | None = None):
        super().__init__(message)
        self.status, self.message, self.field = status, message, field


@dataclass
class User:
    id: int
    email: str
    nickname: str
    instruments: list[str]
    provider: str
    created_at: int

    def json(self) -> dict:
        return {"id": self.id, "email": self.email, "nickname": self.nickname,
                "instruments": self.instruments, "provider": self.provider, "created_at": self.created_at}


def now_ms() -> int:
    return int(time.time() * 1000)


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations, 32)
    b64 = base64.b64encode
    return f"pbkdf2-sha256${iterations}${b64(salt).decode()}${b64(key).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    parts = (stored or "").split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2-sha256" or not parts[1].isdigit():
        return False
    try:
        salt, expected = base64.b64decode(parts[2]), base64.b64decode(parts[3])
    except ValueError:
        return False
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(parts[1]), len(expected))
    return hmac.compare_digest(key, expected)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_code(code: str) -> str:
    return "".join(c for c in code if not c.isspace() and c != "-").upper()


def clean_instruments(items) -> list[str]:
    wanted = {str(i) for i in items or []}
    return [i for i in INSTRUMENTS if i in wanted]


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()




def _check_new_password(password: str) -> None:
    if (not 8 <= len(password) <= 64 or any(c.isspace() for c in password)
            or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password)):
        raise AccountError(422, "비밀번호는 영문과 숫자를 섞어 8~64자로 정해 주세요", "password")


def _device_hash(device: str | None) -> str | None:
    device = (device or "").strip()
    return hashlib.sha256(device.encode()).hexdigest() if device else None


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT,
    nickname      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    instruments   TEXT    NOT NULL DEFAULT '',
    auth_provider TEXT    NOT NULL DEFAULT 'EMAIL',
    terms_agreed_at INTEGER NOT NULL,
    created_at    INTEGER NOT NULL,
    last_login_at INTEGER
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT    PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS bands (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    invite_code TEXT    NOT NULL UNIQUE,
    owner_id    INTEGER NOT NULL REFERENCES users(id),
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS band_members (
    band_id    INTEGER NOT NULL REFERENCES bands(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    instrument TEXT    NOT NULL,
    joined_at  INTEGER NOT NULL,
    PRIMARY KEY (band_id, user_id)
);
CREATE TABLE IF NOT EXISTS shared_scores (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    band_id     INTEGER NOT NULL REFERENCES bands(id) ON DELETE CASCADE,
    work_id     INTEGER NOT NULL,
    job_id      TEXT,
    title       TEXT    NOT NULL,
    instruments TEXT    NOT NULL,
    work_date   TEXT    NOT NULL,
    original    TEXT    NOT NULL DEFAULT '',
    shared_by   INTEGER NOT NULL REFERENCES users(id),
    shared_at   INTEGER NOT NULL,
    UNIQUE (band_id, work_id)
);
-- 보관함: one row per score a member saved. work_id is the id the app gave the score.
CREATE TABLE IF NOT EXISTS works (
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    work_id      INTEGER NOT NULL,
    job_id       TEXT    NOT NULL,
    title        TEXT    NOT NULL,
    instruments  TEXT    NOT NULL DEFAULT '',
    work_date    TEXT    NOT NULL DEFAULT '',
    original     TEXT    NOT NULL DEFAULT '',
    unrecognized TEXT    NOT NULL DEFAULT '',
    personal     INTEGER NOT NULL DEFAULT 0,
    saved_at     INTEGER NOT NULL,
    PRIMARY KEY (user_id, work_id)
);
CREATE TABLE IF NOT EXISTS library_folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    UNIQUE (user_id, name_key),
    UNIQUE (user_id, id)
);
CREATE TABLE IF NOT EXISTS folder_items (
    user_id INTEGER NOT NULL,
    work_id INTEGER NOT NULL,
    folder_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, work_id),
    FOREIGN KEY (user_id, work_id) REFERENCES works(user_id, work_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id, folder_id) REFERENCES library_folders(user_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_folder_items ON folder_items(user_id, folder_id);
CREATE INDEX IF NOT EXISTS idx_works_job ON works(job_id);
CREATE INDEX IF NOT EXISTS idx_members_user ON band_members(user_id);
CREATE INDEX IF NOT EXISTS idx_scores_job ON shared_scores(job_id);
-- Star ratings (1-5) the app collects under each score, to see which results need work.
-- One row per score and rater; rater 0 is someone who was not logged in. Kept after the job is deleted.
CREATE TABLE IF NOT EXISTS ratings (
    job_id      TEXT    NOT NULL,
    rater       INTEGER NOT NULL DEFAULT 0,
    stars       INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    title       TEXT    NOT NULL DEFAULT '',
    instruments TEXT    NOT NULL DEFAULT '',
    rated_at    INTEGER NOT NULL,
    assigned_model TEXT,
    applied_model TEXT,
    model_sha256 TEXT,
    assignment_probability REAL,
    predicted_guitars INTEGER,
    PRIMARY KEY (job_id, rater)
);
-- One row for every job, including unrated and failed jobs. No song title. user_id is the member who
-- uploaded it (null when no login was sent) and mode is band or personal, so failed and rejected jobs
-- can also be counted per account (beta plan I1; terms v2 article 6).
CREATE TABLE IF NOT EXISTS experiment_jobs (
    job_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    processing_seconds REAL,
    audio_duration_seconds REAL,
    stage_times_json TEXT,
    failure_code TEXT,
    rejection_reason TEXT,
    assigned_model TEXT,
    applied_model TEXT,
    model_sha256 TEXT,
    model_manifest_sha256 TEXT,
    assignment_probability REAL,
    predicted_guitars INTEGER,
    experiment_eligible INTEGER
);
CREATE INDEX IF NOT EXISTS idx_experiment_jobs_model ON experiment_jobs(assigned_model, state);
-- Problems reported from the app (score menu and My info, beta plan I10). Feedback on a score itself
-- goes to ratings; this is for using the app. user_id is null when no login was sent.
CREATE TABLE IF NOT EXISTS bug_reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER,
    created_at  INTEGER NOT NULL,
    screen      TEXT NOT NULL DEFAULT '',
    job_id      TEXT,
    what        TEXT NOT NULL,
    steps       TEXT NOT NULL DEFAULT '',
    contact     TEXT NOT NULL DEFAULT '',
    app_version TEXT NOT NULL DEFAULT '',
    device      TEXT NOT NULL DEFAULT '',
    os          TEXT NOT NULL DEFAULT ''
);
-- App events (beta plan I5): funnel, feature use, progress shown, errors and phone-side times.
-- user_id is null before login. created_at is the server time (ms), client_at the phone's clock (ms).
CREATE TABLE IF NOT EXISTS app_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER,
    created_at  INTEGER NOT NULL,
    client_at   INTEGER,
    event       TEXT NOT NULL,          -- event name (plan 3.2); not 'name', which the extract drops
    job_id      TEXT,
    props_json  TEXT NOT NULL DEFAULT '{}',
    app_version TEXT NOT NULL DEFAULT '',
    device      TEXT NOT NULL DEFAULT '',
    os          TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_app_events_time ON app_events(created_at);
-- API response times (beta plan I8): one row per request, route template only (no ids, no query values).
CREATE TABLE IF NOT EXISTS request_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  INTEGER NOT NULL,
    method      TEXT NOT NULL,
    route       TEXT NOT NULL,
    status      INTEGER NOT NULL,
    duration_ms REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_request_log_time ON request_log(created_at);
-- songs the server has put into their owner's library itself (once per song, so a later delete stays)
CREATE TABLE IF NOT EXISTS auto_saved_jobs (
    job_id   TEXT PRIMARY KEY,
    saved_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS email_codes (
    email        TEXT    NOT NULL,
    purpose      TEXT    NOT NULL,          -- signup or reset
    code_hash    TEXT    NOT NULL,
    expires_at   INTEGER NOT NULL,
    attempts     INTEGER NOT NULL DEFAULT 0,
    sent_at      INTEGER NOT NULL,
    window_start INTEGER NOT NULL,          -- codes sent to this address since window_start (one hour)
    window_sends INTEGER NOT NULL,
    PRIMARY KEY (email, purpose)
);
"""


class Accounts:
    """All member and band rules. One connection behind a lock: the API runs in one Pod."""

    def __init__(self, path: Path | str, clock=now_ms, email_verification: bool = False,
                 code_key: bytes | None = None):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        # One connection is shared by every request thread. Reads used to run without the lock, so two
        # requests at once could break each other's statement ("bad parameter or other API misuse") or get no
        # row: a valid login then answered 401 and the app logged the user out (2026-12-05, beta check).
        self.db = _LockedConnection(conn, self.lock)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.clock = clock
        # New members must enter a code sent to their email (only when the server can send mail).
        self.email_verification = email_verification
        # Emailed codes are stored as HMAC(code_key, …). The key never touches the DB, so a copy of the DB
        # (or a backup) cannot be used to try all 1,000,000 codes offline. A new key on each start only means
        # codes sent before a restart stop working (they last 10 minutes anyway).
        self._code_key = code_key or secrets.token_bytes(32)
        with self.lock:
            self.db.executescript(SCHEMA)
            self._migrate()
            self._remove_old_demo()

    # ---------- helpers ----------

    def _migrate(self) -> None:
        """Columns added after the first release. SQLite cannot add them in CREATE TABLE IF NOT EXISTS."""
        def add(table: str, column: str, decl: str) -> None:
            have = {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if column not in have:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        add("users", "photo_at", "INTEGER")          # when the profile photo last changed (null = no photo)
        add("users", "ui_dark", "INTEGER")           # My info: dark mode (null = never set on any phone)
        add("users", "ui_lang", "TEXT")              # My info: app language, ko or en (null = never set)
        add("sessions", "device_hash", "TEXT")       # SHA-256 of the phone's device id (null = an older app)
        add("sessions", "last_seen_at", "INTEGER")   # last call with this token
        self.db.execute("UPDATE sessions SET last_seen_at = created_at WHERE last_seen_at IS NULL")
        # Scores shared without a job number (the sharing phone had not opened the score yet, 12/8 beta):
        # take it from the sharer's library so members can open the files.
        self.db.execute(
            """UPDATE shared_scores SET job_id = (
                   SELECT w.job_id FROM works w
                   WHERE w.user_id = shared_scores.shared_by AND w.work_id = shared_scores.work_id
                     AND w.job_id IS NOT NULL AND w.personal = 0)
               WHERE job_id IS NULL AND EXISTS (
                   SELECT 1 FROM works w
                   WHERE w.user_id = shared_scores.shared_by AND w.work_id = shared_scores.work_id
                     AND w.job_id IS NOT NULL AND w.personal = 0)""")
        add("ratings", "comment", "TEXT NOT NULL DEFAULT ''")  # optional words after the stars
        for column, kind in (("assigned_model", "TEXT"), ("applied_model", "TEXT"),
                             ("model_sha256", "TEXT"), ("assignment_probability", "REAL"),
                             ("predicted_guitars", "INTEGER")):
            add("ratings", column, kind)
        add("experiment_jobs", "user_id", "INTEGER")  # who uploaded the job (null: unknown)
        add("experiment_jobs", "mode", "TEXT")        # band or personal
        add("experiment_jobs", "audio_duration_seconds", "REAL")
        add("experiment_jobs", "stage_times_json", "TEXT")
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_experiment_jobs_user ON experiment_jobs(user_id)")

    def _tx(self):
        return _Tx(self)

    def _one(self, sql: str, *args):
        return self.db.execute(sql, args).fetchone()

    def _user(self, row) -> User:
        return User(row["id"], row["email"], row["nickname"],
                    [i for i in row["instruments"].split(",") if i], row["auth_provider"], row["created_at"])

    def user(self, user_id: int) -> User | None:
        row = self._one("SELECT * FROM users WHERE id = ?", user_id)
        return self._user(row) if row else None

    def _new_session(self, user_id: int, device: str | None = None) -> str:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        self.db.execute("INSERT INTO sessions (token_hash, user_id, created_at, device_hash, last_seen_at)"
                        " VALUES (?, ?, ?, ?, ?)", (_token_hash(token), user_id, now, _device_hash(device), now))
        self.db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, user_id))
        return token

    def _logged_in_elsewhere(self, user_id: int, device: str | None) -> bool:
        """Another phone holds a session it used recently. Older apps (no device id) never block."""
        since = self.clock() - int(SESSION_IDLE_DAYS * 86_400_000)
        mine = _device_hash(device)
        row = self._one("SELECT 1 FROM sessions WHERE user_id = ? AND device_hash IS NOT NULL"
                        " AND (? IS NULL OR device_hash != ?) AND last_seen_at >= ?",
                        user_id, mine, mine, since)
        return row is not None

    # ---------- members ----------

    def email_taken(self, email: str) -> bool:
        return self._one("SELECT 1 FROM users WHERE email = ?", normalize_email(email)) is not None

    def nickname_taken(self, nickname: str, except_user: int | None = None) -> bool:
        return self._one("SELECT 1 FROM users WHERE nickname = ? COLLATE NOCASE AND id != ?",
                         nickname.strip(), except_user or 0) is not None

    def sign_up(self, email: str, password: str, nickname: str, instruments,
                device: str | None = None, code: str | None = None) -> tuple[User, str]:
        email, nickname = normalize_email(email), nickname.strip()
        if len(email) > 254 or not EMAIL_RE.match(email):
            raise AccountError(422, "이메일 형식이 올바르지 않아요", "email")
        _check_new_password(password)
        if not NICK_RE.match(nickname):
            raise AccountError(422, "닉네임은 한글, 영문, 숫자, _로 2~12자예요", "nickname")
        hashed = hash_password(password)  # slow; outside the lock
        with self.lock, self._tx():
            if self.email_taken(email):
                raise AccountError(409, "이미 가입된 이메일이에요", "email")
            if self.nickname_taken(nickname):
                raise AccountError(409, "이미 사용 중인 닉네임이에요", "nickname")
            if self.email_verification:  # used up only if the account is really made (same transaction)
                self._use_email_code(email, "signup", code or "", consume=True)
            now = self.clock()
            cur = self.db.execute(
                "INSERT INTO users (email, password_hash, nickname, instruments, terms_agreed_at, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (email, hashed, nickname, ",".join(clean_instruments(instruments)), now, now))
            token = self._new_session(cur.lastrowid, device)
            return self.user(cur.lastrowid), token

    def login(self, email: str, password: str, device: str | None = None,
              force: bool = False) -> tuple[User, str] | None:
        """None for a wrong email or password. AccountError 409 (a warning) while another phone is logged in,
        unless force. Otherwise every other session of the account ends: one phone at a time."""
        row = self._one("SELECT * FROM users WHERE email = ?", normalize_email(email))
        if row is None or not verify_password(password, row["password_hash"]):
            return None
        with self.lock, self._tx():
            if not force and self._logged_in_elsewhere(row["id"], device):
                raise AccountError(409, "다른 핸드폰에서 로그인중입니다. 돌리고 있는 곡이 있으면 취소됩니다", "session")
            self.db.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
            return self._user(row), self._new_session(row["id"], device)

    def user_for_token(self, token: str) -> User | None:
        row = self._one("SELECT u.*, s.last_seen_at AS seen FROM sessions s JOIN users u ON u.id = s.user_id"
                        " WHERE s.token_hash = ?", _token_hash(token))
        if row is None:
            return None
        now = self.clock()
        if (row["seen"] or 0) < now - SEEN_EVERY_MS:
            with self.lock:
                self.db.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (now, _token_hash(token)))
        return self._user(row)

    def logout(self, token: str) -> None:
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))

    def check_password(self, user: User, password: str) -> None:
        """AccountError 401 (field password) unless the password is the account's own."""
        row = self._one("SELECT password_hash FROM users WHERE id = ?", user.id)
        if row is None or not verify_password(str(password or ""), row["password_hash"]):
            raise AccountError(401, "비밀번호가 맞지 않아요", "password")

    # ---------- emailed codes (sign-up check, password reset) ----------

    def new_email_code(self, email: str, purpose: str) -> str | None:
        """A fresh 6-digit code for this address, to be emailed. None when nothing should be sent: a reset for
        an address with no password account (the answer looks the same, so nobody learns who has an account).
        AccountError: bad address, already registered (signup), or asked again too soon."""
        email = normalize_email(email)
        if purpose not in EMAIL_PURPOSES:
            raise AccountError(422, "알 수 없는 요청이에요", "purpose")
        if len(email) > 254 or not EMAIL_RE.match(email):
            raise AccountError(422, "이메일 형식이 올바르지 않아요", "email")
        with self.lock, self._tx():
            if purpose == "signup" and self.email_taken(email):
                raise AccountError(409, "이미 가입된 이메일이에요", "email")
            now = self.clock()
            row = self._one("SELECT * FROM email_codes WHERE email = ? AND purpose = ?", email, purpose)
            window_start, window_sends = now, 0
            if row is not None:
                wait = row["sent_at"] + EMAIL_CODE_RESEND_MS - now
                if wait > 0:
                    raise AccountError(429, f"{(wait + 999) // 1000}초 뒤에 다시 받을 수 있어요", "code")
                if now - row["window_start"] < 3_600_000:
                    window_start, window_sends = row["window_start"], row["window_sends"]
                if window_sends >= EMAIL_CODES_PER_HOUR:
                    raise AccountError(429, "인증코드를 너무 많이 요청했어요. 1시간 뒤에 다시 해 주세요", "code")
            code = f"{secrets.randbelow(1_000_000):06d}"
            # A reset for an address with no password account is recorded the same way (same resend wait and
            # hourly limit), but with a hash no code can match, and nothing is sent. So the answers for
            # registered and unknown addresses never differ.
            send = True
            if purpose == "reset":
                user = self._one("SELECT password_hash FROM users WHERE email = ?", email)
                send = user is not None and bool(user["password_hash"])
            stored = self._code_hash(email, purpose, code) if send else "unusable:" + secrets.token_hex(32)
            self.db.execute(
                "INSERT OR REPLACE INTO email_codes (email, purpose, code_hash, expires_at, attempts, sent_at,"
                " window_start, window_sends) VALUES (?, ?, ?, ?, 0, ?, ?, ?)",
                (email, purpose, stored, now + EMAIL_CODE_TTL_MS, now, window_start, window_sends + 1))
            return code if send else None

    def _code_hash(self, email: str, purpose: str, code: str) -> str:
        return hmac.new(self._code_key, f"{purpose}:{email}:{code}".encode(), hashlib.sha256).hexdigest()

    def forget_email_code(self, email: str, purpose: str) -> None:
        """The mail could not be sent: let the member ask again at once."""
        with self.lock:
            self.db.execute("DELETE FROM email_codes WHERE email = ? AND purpose = ?", (normalize_email(email), purpose))

    def check_email_code(self, email: str, purpose: str, code: str) -> None:
        """AccountError unless the code is right. Does not use it up (the app checks it before the last step)."""
        with self.lock, self._tx():
            self._use_email_code(normalize_email(email), purpose, code, consume=False)

    def _use_email_code(self, email: str, purpose: str, code: str, consume: bool) -> None:
        row = self._one("SELECT * FROM email_codes WHERE email = ? AND purpose = ?", email, purpose)
        if row is None or row["expires_at"] < self.clock():
            raise AccountError(422, "인증코드가 없거나 만료됐어요. 인증코드를 다시 받아 주세요", "code")
        if row["attempts"] >= EMAIL_CODE_MAX_TRIES:
            raise AccountError(429, "인증코드를 여러 번 틀렸어요. 인증코드를 다시 받아 주세요", "code")
        given = re.sub(r"\s", "", str(code or ""))
        if not hmac.compare_digest(self._code_hash(email, purpose, given), row["code_hash"]):
            # Counted outside the caller's transaction, which is rolled back by this error.
            self.db.execute("UPDATE email_codes SET attempts = attempts + 1 WHERE email = ? AND purpose = ?",
                            (email, purpose))
            if self.db.in_transaction:
                self.db.execute("COMMIT")
                self.db.execute("BEGIN IMMEDIATE")
            raise AccountError(422, "인증코드가 맞지 않아요", "code")
        if consume:
            self.db.execute("DELETE FROM email_codes WHERE email = ? AND purpose = ?", (email, purpose))

    def reset_password(self, email: str, code: str, password: str) -> None:
        """Sets a new password with an emailed reset code and logs the account out on every phone."""
        email = normalize_email(email)
        _check_new_password(password)
        hashed = hash_password(password)  # slow; outside the lock
        with self.lock, self._tx():
            self._use_email_code(email, "reset", code, consume=True)
            row = self._one("SELECT id FROM users WHERE email = ?", email)
            if row is None:  # deleted after the code was sent
                raise AccountError(422, "인증코드가 없거나 만료됐어요. 인증코드를 다시 받아 주세요", "code")
            self.db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hashed, row["id"]))
            self.db.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))

    def owned_jobs(self, user: User) -> set[str]:
        """Job ids in this member's library."""
        rows = self.db.execute("SELECT job_id FROM works WHERE user_id = ?", (user.id,)).fetchall()
        return {r["job_id"] for r in rows}

    def delete_account(self, user: User) -> None:
        """회원 탈퇴. The account, its sessions, library rows and band memberships go.
        Bands keep going without the member (the earliest member becomes owner, an empty band is deleted),
        scores the member shared stay in the band under the band owner's name (terms article 5).
        Ratings, job records, problem reports and app events stay for the beta analysis but no longer point to the account
        (ratings of songs that stay become anonymous, rater 0, and ratings of the member's own songs are deleted with them; the contact left in a problem report is erased)."""
        with self.lock, self._tx():
            bands = [r["band_id"] for r in self.db.execute(
                "SELECT band_id FROM band_members WHERE user_id = ?", (user.id,)).fetchall()]
            for band_id in bands:
                self.db.execute("DELETE FROM band_members WHERE band_id = ? AND user_id = ?", (band_id, user.id))
                first = self._one("SELECT user_id FROM band_members WHERE band_id = ? ORDER BY joined_at, user_id",
                                  band_id)
                if first is None:
                    self.db.execute("DELETE FROM bands WHERE id = ?", (band_id,))
                else:
                    self.db.execute("UPDATE bands SET owner_id = ? WHERE id = ? AND owner_id = ?",
                                    (first["user_id"], band_id, user.id))
            # a band the member owned without being a member (should not happen) must not block the delete
            self.db.execute("DELETE FROM bands WHERE owner_id = ? AND id NOT IN (SELECT band_id FROM band_members)",
                            (user.id,))
            self.db.execute("""UPDATE shared_scores SET shared_by = (SELECT owner_id FROM bands b WHERE b.id = band_id)
                               WHERE shared_by = ?""", (user.id,))
            self.db.execute("UPDATE OR IGNORE ratings SET rater = 0 WHERE rater = ?", (user.id,))
            self.db.execute("DELETE FROM ratings WHERE rater = ?", (user.id,))
            self.db.execute("UPDATE experiment_jobs SET user_id = NULL WHERE user_id = ?", (user.id,))
            self.db.execute("UPDATE bug_reports SET user_id = NULL, contact = '' WHERE user_id = ?", (user.id,))
            self.db.execute("UPDATE app_events SET user_id = NULL WHERE user_id = ?", (user.id,))
            self.db.execute("DELETE FROM users WHERE id = ?", (user.id,))  # sessions, works cascade

    def update_profile(self, user: User, nickname: str, instruments) -> User:
        nickname = nickname.strip()
        if not NICK_RE.match(nickname):
            raise AccountError(422, "닉네임은 한글, 영문, 숫자, _로 2~12자예요", "nickname")
        with self.lock, self._tx():
            if self.nickname_taken(nickname, user.id):
                raise AccountError(409, "이미 사용 중인 닉네임이에요", "nickname")
            self.db.execute("UPDATE users SET nickname = ?, instruments = ? WHERE id = ?",
                            (nickname, ",".join(clean_instruments(instruments)), user.id))
            return self.user(user.id)

    # ---------- bands ----------

    def _band(self, band_id: int):
        row = self._one("SELECT * FROM bands WHERE id = ?", band_id)
        if row is None:
            raise AccountError(404, "밴드를 찾을 수 없어요")
        return row

    def _member_band(self, user: User, band_id: int):
        band = self._band(band_id)
        if self._one("SELECT 1 FROM band_members WHERE band_id = ? AND user_id = ?", band_id, user.id) is None:
            raise AccountError(403, "이 밴드의 멤버가 아니에요")
        return band

    @staticmethod
    def _band_json(row) -> dict:
        return {"id": row["id"], "name": row["name"], "invite_code": row["invite_code"],
                "owner_id": row["owner_id"], "created_at": row["created_at"]}

    @staticmethod
    def _check_name(name: str) -> str:
        name = name.strip()
        if not name:
            raise AccountError(422, "밴드 이름을 입력해 주세요", "name")
        if len(name) > NAME_MAX:
            raise AccountError(422, f"밴드 이름은 {NAME_MAX}자까지 쓸 수 있어요", "name")
        return name

    @staticmethod
    def _check_parts(instruments) -> str:
        """What a member plays in this band: one or more parts (the app lets members pick several).
        Accepts a list or a single name; stored comma-separated in band_members.instrument."""
        items = instruments if isinstance(instruments, list) else [instruments]
        parts = list(dict.fromkeys(str(i) for i in items if str(i) in BAND_PARTS))
        if not parts:
            raise AccountError(422, "연주하는 악기를 골라 주세요", "instrument")
        return ",".join(parts)

    @staticmethod
    def _split(parts: str) -> list[str]:
        return [i for i in (parts or "").split(",") if i]

    def bands_of(self, user: User) -> list[dict]:
        rows = self.db.execute(
            """SELECT b.*, m.instrument AS my_instrument,
                      (SELECT COUNT(*) FROM band_members x WHERE x.band_id = b.id) AS member_count,
                      (SELECT COUNT(*) FROM shared_scores s WHERE s.band_id = b.id) AS score_count
               FROM bands b JOIN band_members m ON m.band_id = b.id
               WHERE m.user_id = ? ORDER BY m.joined_at DESC, b.id DESC""", (user.id,)).fetchall()
        return [{"band": self._band_json(r), "member_count": r["member_count"], "score_count": r["score_count"],
                 "my_instrument": (self._split(r["my_instrument"]) or [""])[0],
                 "my_instruments": self._split(r["my_instrument"])} for r in rows]

    def detail(self, user: User, band_id: int) -> dict:
        band = self._member_band(user, band_id)
        members = self.db.execute(
            """SELECT m.user_id, u.nickname, u.photo_at, m.instrument FROM band_members m JOIN users u ON u.id = m.user_id
               WHERE m.band_id = ? ORDER BY m.joined_at, m.user_id""", (band_id,)).fetchall()
        scores = self.db.execute(
            """SELECT s.*, u.nickname AS shared_by_name FROM shared_scores s JOIN users u ON u.id = s.shared_by
               WHERE s.band_id = ? ORDER BY s.shared_at DESC, s.id DESC""", (band_id,)).fetchall()
        return {
            "band": self._band_json(band),
            "members": [{"user_id": m["user_id"], "nickname": m["nickname"],
                         "instrument": (self._split(m["instrument"]) or [""])[0],
                         "instruments": self._split(m["instrument"]), "photo_at": m["photo_at"],
                         "is_owner": m["user_id"] == band["owner_id"]} for m in members],
            "scores": [{"id": s["id"], "work_id": s["work_id"], "job_id": s["job_id"], "title": s["title"],
                        "instruments": [i for i in s["instruments"].split(",") if i], "date": s["work_date"],
                        "original": [i for i in s["original"].split(",") if i], "shared_by": s["shared_by"],
                        "shared_by_name": s["shared_by_name"], "shared_at": s["shared_at"]} for s in scores],
        }

    def create_band(self, user: User, name: str, instrument) -> dict:
        name, instrument = self._check_name(name), self._check_parts(instrument)
        with self.lock, self._tx():
            for _ in range(20):
                code = "".join(secrets.choice(CODE_CHARS) for _ in range(CODE_LENGTH))
                if self._one("SELECT 1 FROM bands WHERE invite_code = ?", code) is None:
                    break
            else:
                raise AccountError(503, "초대 코드를 만들지 못했어요. 다시 시도해 주세요")
            now = self.clock()
            cur = self.db.execute("INSERT INTO bands (name, invite_code, owner_id, created_at) VALUES (?, ?, ?, ?)",
                                  (name, code, user.id, now))
            self.db.execute("INSERT INTO band_members VALUES (?, ?, ?, ?)", (cur.lastrowid, user.id, instrument, now))
            return self._band_json(self._band(cur.lastrowid))

    def join(self, user: User, code: str, instrument) -> dict:
        code, instrument = normalize_code(code), self._check_parts(instrument)
        if len(code) != CODE_LENGTH or any(c not in CODE_CHARS for c in code):
            raise AccountError(422, f"초대 코드는 영문·숫자 {CODE_LENGTH}자리예요", "code")
        with self.lock, self._tx():
            band = self._one("SELECT * FROM bands WHERE invite_code = ?", code)
            if band is None:
                raise AccountError(404, "이 초대 코드로 된 밴드가 없어요", "code")
            if self._one("SELECT 1 FROM band_members WHERE band_id = ? AND user_id = ?", band["id"], user.id):
                raise AccountError(409, "이미 참여 중인 밴드예요", "code")
            members = self._one("SELECT COUNT(*) AS n FROM band_members WHERE band_id = ?", band["id"])["n"]
            if members >= MEMBERS_MAX:
                raise AccountError(409, f"이 밴드는 인원이 가득 찼어요 (최대 {MEMBERS_MAX}명)", "code")
            self.db.execute("INSERT INTO band_members VALUES (?, ?, ?, ?)",
                            (band["id"], user.id, instrument, self.clock()))
            return self._band_json(band)

    def leave(self, user: User, band_id: int) -> None:
        with self.lock, self._tx():
            band = self._member_band(user, band_id)
            self.db.execute("DELETE FROM band_members WHERE band_id = ? AND user_id = ?", (band_id, user.id))
            first = self._one("SELECT user_id FROM band_members WHERE band_id = ? ORDER BY joined_at, user_id",
                              band_id)
            if first is None:  # the last member left: the band goes too
                self.db.execute("DELETE FROM bands WHERE id = ?", (band_id,))
            elif band["owner_id"] == user.id:  # the earliest member becomes the owner
                self.db.execute("UPDATE bands SET owner_id = ? WHERE id = ?", (first["user_id"], band_id))

    def rename_band(self, user: User, band_id: int, name: str) -> dict:
        name = self._check_name(name)
        with self.lock, self._tx():
            band = self._member_band(user, band_id)
            if band["owner_id"] != user.id:
                raise AccountError(403, "방장만 밴드 이름을 바꿀 수 있어요")
            self.db.execute("UPDATE bands SET name = ? WHERE id = ?", (name, band_id))
            return self._band_json(self._band(band_id))

    # ---------- shared scores ----------

    def library_work(self, user: User, work_id) -> dict | None:
        """This member's library entry for work_id ({job_id, personal}), or None."""
        try:
            row = self._one("SELECT job_id, personal FROM works WHERE user_id = ? AND work_id = ?", user.id, int(work_id))
        except (TypeError, ValueError):
            return None
        return {"job_id": row["job_id"], "personal": bool(row["personal"])} if row is not None else None

    def job_of_work(self, user: User, work_id) -> str | None:
        """The server job number of a band (not personal) score in this member's library, or None."""
        w = self.library_work(user, work_id)
        return w["job_id"] if w is not None and not w["personal"] else None

    def share(self, user: User, band_id: int, work: dict) -> bool:
        """True if newly shared, False if this band already has the score.
        A phone that has not opened the score yet sends no job number (12/8 beta: members saw a blank score);
        the member's library has it, so it is taken from there."""
        with self.lock, self._tx():
            self._member_band(user, band_id)
            job_id = work.get("job_id") or self.job_of_work(user, work.get("work_id"))
            if job_id is not None and not re.fullmatch(r"[0-9a-f]{12}", str(job_id)):
                raise AccountError(422, "작업 번호가 올바르지 않아요", "job_id")
            title = str(work.get("title", "")).strip()[:120]
            if not title:
                raise AccountError(422, "악보 제목이 없어요", "title")
            cur = self.db.execute(
                """INSERT OR IGNORE INTO shared_scores
                   (band_id, work_id, job_id, title, instruments, work_date, original, shared_by, shared_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (band_id, int(work["work_id"]), job_id, title,
                 ",".join(str(i) for i in work.get("instruments", [])), str(work.get("date", "")),
                 ",".join(str(i) for i in work.get("original", [])), user.id, self.clock()))
            if cur.rowcount != 1 and job_id is not None:  # shared before without a job number: fill it in now
                self.db.execute("UPDATE shared_scores SET job_id = ? WHERE band_id = ? AND work_id = ? AND job_id IS NULL",
                                (job_id, band_id, int(work["work_id"])))
            return cur.rowcount == 1

    def rename_score(self, user: User, band_id: int, score_id: int, title: str) -> None:
        title = title.strip()[:120]
        if not title:
            raise AccountError(422, "악보 이름을 입력해 주세요", "title")
        with self.lock, self._tx():
            band = self._member_band(user, band_id)
            row = self._one("SELECT shared_by FROM shared_scores WHERE id = ? AND band_id = ?", score_id, band_id)
            if row is None:
                raise AccountError(404, "공유된 악보를 찾을 수 없어요")
            if row["shared_by"] != user.id and band["owner_id"] != user.id:
                raise AccountError(403, "공유한 사람이나 방장만 이름을 바꿀 수 있어요")
            self.db.execute("UPDATE shared_scores SET title = ? WHERE id = ?", (title, score_id))

    def rename_my_work(self, user: User, work_id: int, title: str) -> None:
        """Rename my score in my library and in every band I shared it to."""
        title = title.strip()[:120]
        if title:
            with self.lock, self._tx():
                self.db.execute("UPDATE shared_scores SET title = ? WHERE shared_by = ? AND work_id = ?",
                                (title, user.id, work_id))
                self.db.execute("UPDATE works SET title = ? WHERE user_id = ? AND work_id = ?",
                                (title, user.id, work_id))

    def work_shared(self, user: User, work_id: int) -> bool:
        return self._one("SELECT 1 FROM shared_scores WHERE shared_by = ? AND work_id = ?", user.id, work_id) is not None

    def job_shared(self, job_id: str) -> bool:
        """Band members open a shared score from the server, so its job must not be deleted."""
        return self._one("SELECT 1 FROM shared_scores WHERE job_id = ?", job_id) is not None

    # ---------- library (보관함) ----------

    @staticmethod
    def _work_json(r) -> dict:
        split = lambda v: [i for i in (v or "").split(",") if i]
        return {"work_id": r["work_id"], "job_id": r["job_id"], "title": r["title"],
                "instruments": split(r["instruments"]), "date": r["work_date"], "original": split(r["original"]),
                "unrecognized": split(r["unrecognized"]), "personal": bool(r["personal"]), "saved_at": r["saved_at"]}

    def folders(self, user: User) -> list[dict]:
        rows = self.db.execute(
            """SELECT f.id, f.name, i.work_id FROM library_folders f LEFT JOIN folder_items i
               ON i.user_id=f.user_id AND i.folder_id=f.id WHERE f.user_id=? ORDER BY f.id, i.work_id""",
            (user.id,)).fetchall()
        result = {}
        for row in rows:
            folder = result.setdefault(row["id"], {"id": row["id"], "name": row["name"], "work_ids": []})
            if row["work_id"] is not None:
                folder["work_ids"].append(row["work_id"])
        return list(result.values())

    def _require_folder(self, user: User, folder_id: int) -> None:
        if not 0 < folder_id < 2**63 or not self._one(
                "SELECT 1 FROM library_folders WHERE user_id=? AND id=?", user.id, folder_id):
            raise AccountError(404, "Folder not found", "folder_id")

    def name_folder(self, user: User, name, folder_id: int | None = None) -> list[dict]:
        import unicodedata
        name = unicodedata.normalize("NFC", name.strip()) if isinstance(name, str) else ""
        if (not 1 <= len(name) <= 30
                or not any(c.isprintable() and not c.isspace() for c in name)
                or any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in name)):
            raise AccountError(422, "Invalid folder name", "name")
        with self.lock, self._tx():
            if folder_id is not None:
                self._require_folder(user, folder_id)
            duplicate = self._one("SELECT id FROM library_folders WHERE user_id=? AND name_key=?",
                                  user.id, name.casefold())
            if duplicate and duplicate["id"] != folder_id:
                raise AccountError(409, "Folder already exists", "name")
            if folder_id is None:
                self.db.execute("INSERT INTO library_folders(user_id,name,name_key) VALUES(?,?,?)",
                                (user.id, name, name.casefold()))
            else:
                self.db.execute("UPDATE library_folders SET name=?, name_key=? WHERE user_id=? AND id=?",
                                (name, name.casefold(), user.id, folder_id))
            return self.folders(user)

    def delete_folder(self, user: User, folder_id: int) -> list[dict]:
        with self.lock, self._tx():
            self._require_folder(user, folder_id)
            self.db.execute("DELETE FROM library_folders WHERE user_id=? AND id=?", (user.id, folder_id))
            return self.folders(user)

    def move_works(self, user: User, work_ids, folder_id) -> list[dict]:
        def valid_id(value):
            return type(value) is int and 0 < value < 2**63
        if (not isinstance(work_ids, list) or not work_ids or not all(map(valid_id, work_ids))
                or (folder_id is not None and not valid_id(folder_id))):
            raise AccountError(422, "Invalid move request", "work_ids")
        with self.lock, self._tx():
            if folder_id is not None:
                self._require_folder(user, folder_id)
            for work_id in set(work_ids):
                if not self._one("SELECT 1 FROM works WHERE user_id=? AND work_id=?", user.id, work_id):
                    raise AccountError(404, "Score not found", "work_ids")
                if folder_id is None:
                    self.db.execute("DELETE FROM folder_items WHERE user_id=? AND work_id=?", (user.id, work_id))
                else:
                    self.db.execute("""INSERT INTO folder_items(user_id,work_id,folder_id) VALUES(?,?,?)
                                       ON CONFLICT(user_id,work_id) DO UPDATE SET folder_id=excluded.folder_id""",
                                    (user.id, work_id, folder_id))
            return self.folders(user)

    def works(self, user: User) -> list[dict]:
        rows = self.db.execute("SELECT * FROM works WHERE user_id = ? ORDER BY saved_at DESC, work_id DESC",
                               (user.id,)).fetchall()
        return [self._work_json(r) for r in rows]

    def save_work(self, user: User, work_id: int, work: dict) -> dict:
        """Add a score to my library, or update it if it is already there (saved_at stays)."""
        job_id = str(work.get("job_id") or "")
        if not JOB_ID_RE.fullmatch(job_id):
            raise AccountError(422, "작업 번호가 올바르지 않아요", "job_id")
        title = str(work.get("title", "")).strip()[:120]
        if not title:
            raise AccountError(422, "악보 제목이 없어요", "title")
        join = lambda key: ",".join(str(i) for i in (work.get(key) or []) if str(i) in BAND_PARTS)
        with self.lock, self._tx():
            self.db.execute(
                """INSERT INTO works (user_id, work_id, job_id, title, instruments, work_date, original,
                                      unrecognized, personal, saved_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (user_id, work_id) DO UPDATE SET job_id = excluded.job_id, title = excluded.title,
                       instruments = excluded.instruments, work_date = excluded.work_date,
                       original = excluded.original, unrecognized = excluded.unrecognized,
                       personal = excluded.personal""",
                (user.id, int(work_id), job_id, title, join("instruments"), str(work.get("date", ""))[:40],
                 join("original"), join("unrecognized"), 1 if work.get("personal") else 0,
                 int(work.get("saved_at") or self.clock())))
            return self._work_json(self._one("SELECT * FROM works WHERE user_id = ? AND work_id = ?", user.id, int(work_id)))

    def auto_save_work(self, user_id: int, work_id: int, work: dict) -> bool:
        """A finished song goes into its uploader's library even if the app was closed meanwhile.
        Once per song: if the member deletes it later, it stays deleted. An entry the app already saved
        under the same number is kept as it is. True if this call added it."""
        with self.lock, self._tx():
            if self.db.execute("INSERT OR IGNORE INTO auto_saved_jobs (job_id, saved_at) VALUES (?, ?)",
                               (work["job_id"], self.clock())).rowcount != 1:
                return False
            if self._one("SELECT 1 FROM users WHERE id = ?", user_id) is None:
                return False  # the account was deleted while the song was made
            join = lambda key: ",".join(str(i) for i in (work.get(key) or []) if str(i) in BAND_PARTS)
            return self.db.execute(
                """INSERT INTO works (user_id, work_id, job_id, title, instruments, work_date, original,
                                      unrecognized, personal, saved_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id, work_id) DO NOTHING""",
                (user_id, int(work_id), work["job_id"], str(work.get("title") or "")[:120] or "song",
                 join("instruments"), str(work.get("date", ""))[:40], join("original"), join("unrecognized"),
                 1 if work.get("personal") else 0, self.clock())).rowcount == 1

    def delete_work(self, user: User, work_id: int) -> bool:
        with self.lock:
            return self.db.execute("DELETE FROM works WHERE user_id = ? AND work_id = ?",
                                   (user.id, work_id)).rowcount == 1

    def forget_job(self, job_id: str) -> None:
        """The song was deleted from the server: drop it from every library that still lists it."""
        with self.lock:
            self.db.execute("DELETE FROM works WHERE job_id = ?", (job_id,))

    # ---------- profile photos (the file itself lives next to the database, see app.py) ----------

    def set_photo(self, user: User, present: bool) -> int | None:
        stamp = self.clock() if present else None
        with self.lock, self._tx():
            self.db.execute("UPDATE users SET photo_at = ? WHERE id = ?", (stamp, user.id))
        return stamp

    def photo_at(self, user_id: int) -> int | None:
        row = self._one("SELECT photo_at FROM users WHERE id = ?", user_id)
        return row["photo_at"] if row else None

    # ---------- My info settings that follow the account to another phone ----------

    def settings(self, user_id: int) -> dict:
        """Dark mode and language as last saved from any phone; None when never saved."""
        row = self._one("SELECT ui_dark, ui_lang FROM users WHERE id = ?", user_id)
        if not row:
            return {"dark": None, "lang": None}
        return {"dark": None if row["ui_dark"] is None else bool(row["ui_dark"]), "lang": row["ui_lang"]}

    def save_settings(self, user: User, body: dict) -> dict:
        """Save the settings that are in the body (dark: bool, lang: ko/en); leave the others as they are."""
        dark, lang = body.get("dark"), body.get("lang")
        if dark is not None and not isinstance(dark, bool):
            raise AccountError(422, "dark must be true or false", "dark")
        if lang is not None and lang not in ("ko", "en"):
            raise AccountError(422, "lang must be ko or en", "lang")
        with self.lock, self._tx():
            if dark is not None:
                self.db.execute("UPDATE users SET ui_dark = ? WHERE id = ?", (int(dark), user.id))
            if lang is not None:
                self.db.execute("UPDATE users SET ui_lang = ? WHERE id = ?", (lang, user.id))
        return self.settings(user.id)

    # ---------- ratings ----------

    def record_experiment_job(self, job, model: dict | None = None,
                              stage_times: dict | None = None) -> None:
        """Persist every job outcome so unrated and failed jobs remain in the alpha denominator."""
        model = model or {}
        duration = (round(max(0.0, job.finished_at - job.started_at), 3)
                    if job.started_at is not None and job.finished_at is not None else None)
        with self.lock, self._tx():
            self.db.execute(
                """INSERT INTO experiment_jobs (
                       job_id, state, created_at, started_at, finished_at, processing_seconds,
                       failure_code, rejection_reason, assigned_model, applied_model, model_sha256,
                       model_manifest_sha256, assignment_probability, predicted_guitars,
                       experiment_eligible, user_id, mode, audio_duration_seconds, stage_times_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(job_id) DO UPDATE SET
                       user_id = COALESCE(excluded.user_id, experiment_jobs.user_id), mode = excluded.mode,
                       state = excluded.state, started_at = excluded.started_at,
                       finished_at = excluded.finished_at, processing_seconds = excluded.processing_seconds,
                       audio_duration_seconds = COALESCE(excluded.audio_duration_seconds, experiment_jobs.audio_duration_seconds),
                       stage_times_json = COALESCE(excluded.stage_times_json, experiment_jobs.stage_times_json),
                       failure_code = excluded.failure_code, rejection_reason = excluded.rejection_reason,
                       assigned_model = COALESCE(excluded.assigned_model, experiment_jobs.assigned_model),
                       applied_model = CASE WHEN excluded.assigned_model IS NOT NULL
                                            THEN excluded.applied_model ELSE experiment_jobs.applied_model END,
                       model_sha256 = CASE WHEN excluded.assigned_model IS NOT NULL
                                           THEN excluded.model_sha256 ELSE experiment_jobs.model_sha256 END,
                       model_manifest_sha256 = CASE WHEN excluded.assigned_model IS NOT NULL
                                                    THEN excluded.model_manifest_sha256 ELSE experiment_jobs.model_manifest_sha256 END,
                       assignment_probability = CASE WHEN excluded.assigned_model IS NOT NULL
                                                     THEN excluded.assignment_probability ELSE experiment_jobs.assignment_probability END,
                       predicted_guitars = CASE WHEN excluded.assigned_model IS NOT NULL
                                                THEN excluded.predicted_guitars ELSE experiment_jobs.predicted_guitars END,
                       experiment_eligible = CASE WHEN excluded.assigned_model IS NOT NULL
                                                  THEN excluded.experiment_eligible ELSE experiment_jobs.experiment_eligible END""",
                (job.id, job.state, job.created_at, job.started_at, job.finished_at, duration,
                 job.error_code, job.reason, model.get("assigned_model"), model.get("applied_model"),
                 model.get("model_sha256"), model.get("model_manifest_sha256"),
                 model.get("assignment_probability"), model.get("predicted_guitars"),
                 model.get("experiment_eligible"), getattr(job, "user_id", None), getattr(job, "mode", None),
                 getattr(job, "audio_duration_seconds", None),
                 json.dumps(stage_times, sort_keys=True) if stage_times else None))

    def set_experiment_owner(self, job_id: str, user_id: int) -> None:
        """A song uploaded without a login was saved to this member's library: record them as its owner."""
        with self.lock:
            self.db.execute("UPDATE experiment_jobs SET user_id = ? WHERE job_id = ? AND user_id IS NULL",
                            (user_id, job_id))

    def delete_experiment_job(self, job_id: str) -> None:
        """Delete per-song analysis and ratings when the song is deleted (NFR-07)."""
        with self.lock, self._tx():
            self.db.execute("DELETE FROM experiment_jobs WHERE job_id = ?", (job_id,))
            self.db.execute("DELETE FROM ratings WHERE job_id = ?", (job_id,))

    def rate(self, job_id: str, stars, rater: User | None, title: str = "", instruments=(),
             comment=None, *, model: dict | None = None) -> dict:
        """Save (or change) one rater's stars for a score.

        Ratings sent without a login all count as rater 0, so a later anonymous rating of the same
        score replaces the earlier one. The app requires a login, so this only affects direct API use.
        """
        if isinstance(stars, bool) or not isinstance(stars, int) or not 1 <= stars <= 5:
            raise AccountError(422, "별점은 1에서 5 사이예요", "stars")
        parts = [i for i in instruments if i in BAND_PARTS] if isinstance(instruments, list) else []
        # The app sends the stars first and the optional comment afterwards; None keeps the earlier comment.
        words = None if comment is None else str(comment).strip()[:1000]
        # the lock like every other write: _Tx joins a transaction already open on the shared connection
        with self.lock, self._tx():
            self.db.execute(
                """INSERT INTO ratings (job_id, rater, stars, title, instruments, rated_at, comment)
                   VALUES (?, ?, ?, ?, ?, ?, COALESCE(?, ''))
                   ON CONFLICT (job_id, rater) DO UPDATE SET stars = excluded.stars, title = excluded.title,
                   instruments = excluded.instruments, rated_at = excluded.rated_at,
                   comment = COALESCE(?, ratings.comment)""",
                (job_id, rater.id if rater else 0, stars, str(title)[:200], ",".join(parts), self.clock(), words, words))
            # A job's first verified assignment is immutable even if the user changes their stars.
            if model and model.get("assigned_model"):
                self.db.execute(
                    """UPDATE ratings SET assigned_model = ?, applied_model = ?, model_sha256 = ?,
                       assignment_probability = ?, predicted_guitars = ?
                       WHERE job_id = ? AND rater = ? AND assigned_model IS NULL""",
                    (model["assigned_model"], model.get("applied_model"), model.get("model_sha256"),
                     model.get("assignment_probability"), model.get("predicted_guitars"),
                     job_id, rater.id if rater else 0))
            saved = self._one("SELECT comment FROM ratings WHERE job_id = ? AND rater = ?", job_id, rater.id if rater else 0)
        return {"job_id": job_id, "stars": stars, "comment": saved["comment"] if saved else ""}

    def report_bug(self, user: User | None, body: dict) -> dict:
        """Save one problem report from the app. Only `what` is required; everything is cut to a short length."""
        def text(key: str, limit: int) -> str:
            value = body.get(key)
            return value.strip()[:limit] if isinstance(value, str) else ""
        what = text("what", 2000)
        if not what:
            raise AccountError(422, "어떤 문제였는지 적어 주세요", "what")
        job_id = text("job_id", 12)
        with self.lock, self._tx():
            cur = self.db.execute(
                """INSERT INTO bug_reports (user_id, created_at, screen, job_id, what, steps, contact,
                                            app_version, device, os)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user.id if user else None, self.clock(), text("screen", 40),
                 job_id if re.fullmatch(r"[0-9a-f]{12}", job_id) else None, what, text("steps", 2000),
                 text("contact", 200), text("app_version", 40), text("device", 80), text("os", 40)))
        return {"id": cur.lastrowid}

    def save_events(self, user: User | None, rows: list[dict], app_version: str, device: str, os_name: str) -> None:
        """Store app events already checked by telemetry.clean_event (beta plan I5)."""
        if not rows:
            return
        uid = user.id if user else None
        with self.lock, self._tx():
            self.db.executemany(
                """INSERT INTO app_events (user_id, created_at, client_at, event, job_id, props_json,
                                           app_version, device, os) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [(uid, r["created_at"], r["client_at"], r["name"], r["job_id"], r["props_json"],
                  app_version, device, os_name) for r in rows])

    def save_request_times(self, rows: list[tuple]) -> None:
        """(created_at ms, method, route, status, duration ms) rows from telemetry.RequestLog (beta plan I8)."""
        with self.lock, self._tx():
            self.db.executemany("INSERT INTO request_log (created_at, method, route, status, duration_ms)"
                                " VALUES (?, ?, ?, ?, ?)", rows)

    def bug_reports(self) -> list[dict]:
        """Every problem report, newest first (for the team's daily triage).

        The contact a reporter left is not returned: the API key that guards this route ships inside the
        app, so anyone could read it. The team reads contacts from the database on the volume instead."""
        with self.lock:
            rows = self.db.execute("SELECT * FROM bug_reports ORDER BY id DESC").fetchall()
        items = []
        for r in rows:
            item = dict(r)
            item["has_contact"] = bool(item.pop("contact"))
            items.append(item)
        return items

    def ratings(self) -> dict:
        """Every rating, newest first, with the count and average (for the team)."""
        with self.lock:
            rows = self.db.execute("SELECT * FROM ratings ORDER BY rated_at DESC").fetchall()
        items = [{"job_id": r["job_id"], "stars": r["stars"], "title": r["title"],
                  "instruments": [i for i in r["instruments"].split(",") if i], "rated_at": r["rated_at"],
                  "comment": r["comment"],
                  "logged_in": r["rater"] != 0, "assigned_model": r["assigned_model"],
                  "applied_model": r["applied_model"], "model_sha256": r["model_sha256"],
                  "assignment_probability": r["assignment_probability"],
                  "predicted_guitars": r["predicted_guitars"]} for r in rows]
        average = round(sum(i["stars"] for i in items) / len(items), 2) if items else None
        histogram = {str(n): sum(1 for i in items if i["stars"] == n) for n in range(1, 6)}
        return {"count": len(items), "average": average, "histogram": histogram, "ratings": items}

    # ---------- old demo data ----------

    def _remove_old_demo(self) -> None:
        """Earlier versions seeded a demo band (invite code BAND33) with three members who could not
        log in and a demo song that only existed inside the app. The demo was removed on 2026-11-11, so
        delete that band and those placeholder members if an older database still has them."""
        with self._tx():
            self.db.execute("DELETE FROM shared_scores WHERE shared_by IN"
                            " (SELECT id FROM users WHERE email LIKE 'demo_@rocky.invalid' AND password_hash IS NULL)")
            self.db.execute("DELETE FROM bands WHERE invite_code = ? AND owner_id IN"
                            " (SELECT id FROM users WHERE email LIKE 'demo_@rocky.invalid' AND password_hash IS NULL)",
                            (OLD_DEMO_CODE,))
            self.db.execute("DELETE FROM users WHERE email LIKE 'demo_@rocky.invalid' AND password_hash IS NULL")


class _Rows:
    """The finished result of one statement, read while the lock was held."""

    def __init__(self, cur: sqlite3.Cursor):
        self._rows = cur.fetchall() if cur.description is not None else []
        self._next = 0
        self.description, self.lastrowid, self.rowcount = cur.description, cur.lastrowid, cur.rowcount

    def fetchone(self):
        if self._next >= len(self._rows):
            return None
        self._next += 1
        return self._rows[self._next - 1]

    def fetchall(self):
        rest, self._next = self._rows[self._next:], len(self._rows)
        return rest

    def __iter__(self):
        return iter(self.fetchall())


class _LockedConnection:
    """The shared connection: each statement runs and is read to the end under the accounts lock."""

    def __init__(self, conn: sqlite3.Connection, lock):
        self._conn, self._lock = conn, lock

    def execute(self, sql: str, args=()):
        with self._lock:
            return _Rows(self._conn.execute(sql, args))

    def executemany(self, sql: str, rows):
        with self._lock:
            return _Rows(self._conn.executemany(sql, rows))

    def executescript(self, script: str):
        with self._lock:
            return self._conn.executescript(script)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _Tx:
    """BEGIN … COMMIT, or ROLLBACK on an error. Nested use joins the outer transaction."""

    def __init__(self, acc: Accounts):
        self.acc, self.outer = acc, False

    def __enter__(self):
        self.outer = not self.acc.db.in_transaction
        if self.outer:
            self.acc.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, exc_type, *_):
        if self.outer:
            self.acc.db.execute("ROLLBACK" if exc_type else "COMMIT")
        return False
