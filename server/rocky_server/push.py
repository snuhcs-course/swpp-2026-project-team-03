"""Optional alert pushes for completed library jobs, drained by the API process."""
import logging
import os
from pathlib import Path
import threading
import time

from .accounts import _token_hash


class ApplePush:
    def __init__(self, accounts):
        self.db = accounts.db
        self.topic = os.getenv("ROCKY_APNS_TOPIC", "")
        self.enabled = False
        self.stop = threading.Event()
        self.jwt_time = 0
        path = os.getenv("ROCKY_APNS_KEY_FILE")
        if not path:
            return
        import jwt
        self.key = Path(path).read_bytes()
        self.kid = os.environ["ROCKY_APNS_KEY_ID"]
        self.team = os.environ["ROCKY_APNS_TEAM_ID"]
        if not self.topic or not self.kid or not self.team:
            raise ValueError("APNs requires a topic, team and key ID")
        self.host = {"sandbox": "api.sandbox.push.apple.com", "production": "api.push.apple.com"}[
            os.environ.get("ROCKY_APNS_ENV", "sandbox")]
        self.sign = jwt.encode
        self.headers()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS apple_devices (
                session TEXT PRIMARY KEY REFERENCES sessions(token_hash) ON DELETE CASCADE,
                token TEXT NOT NULL UNIQUE, lang TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS apple_alerts (
                job TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES apple_devices(session) ON DELETE CASCADE,
                attempts INTEGER DEFAULT 0, due INTEGER
            );
            CREATE INDEX IF NOT EXISTS apple_due ON apple_alerts(due);
        """)
        self.enabled = True

    def register(self, session, token, lang):
        self.db.execute("""INSERT OR REPLACE INTO apple_devices(session,token,lang)
            VALUES (?,?,?) ON CONFLICT(session) DO UPDATE SET token=excluded.token, lang=excluded.lang""",
            (_token_hash(session), token, lang))

    def queue(self, job):
        if self.enabled:
            self.db.execute("""INSERT OR IGNORE INTO apple_alerts(job,session,due)
                SELECT ?, d.session, ? FROM apple_devices d JOIN sessions s ON s.token_hash=d.session
                WHERE s.user_id=? ORDER BY s.last_seen_at DESC LIMIT 1""", (job.id, int(time.time()), job.user_id))

    def headers(self):
        now = int(time.time())
        if now - self.jwt_time >= 2700:
            self.jwt = self.sign({"iss": self.team, "iat": now}, self.key, algorithm="ES256", headers={"kid": self.kid})
            self.jwt_time = now
        return {"authorization": "bearer " + self.jwt, "apns-topic": self.topic,
                "apns-push-type": "alert", "apns-priority": "10"}

    def drain_one(self, client):
        now = int(time.time())
        row = self.db.execute("""SELECT a.*, d.token, d.lang FROM apple_alerts a
            JOIN apple_devices d ON a.session=d.session WHERE due<=? ORDER BY due LIMIT 1""", (now,)).fetchone()
        if not row:
            return False
        job = row["job"]
        # Claim before network I/O. A crashed process leaves a short lease.
        claim = self.db.execute("UPDATE apple_alerts SET due=? WHERE job=? AND due=?",
                                (now + 90, job, row["due"]))
        if not claim.rowcount:
            return False
        body = "Your score is ready in Library." if row["lang"] == "en" else "악보가 완성됐어요. 보관함에서 확인하세요."
        try:
            response = client.post(f"https://{self.host}/3/device/{row['token']}",
                                   headers={**self.headers(), "apns-collapse-id": job},
                                   json={"aps": {"alert": {"title": "ROCKY", "body": body}, "sound": "default"},
                                         "job_id": job})
            status = response.status_code
            if status == 410 or (status == 400 and response.json().get("reason") == "BadDeviceToken"):
                self.db.execute("DELETE FROM apple_devices WHERE session=? AND token=?", (row["session"], row["token"]))
        except Exception:
            # Transport exceptions may contain the device URL. Never log it.
            status = 503
        attempt = row["attempts"] + 1
        retry = (status == 429 or status >= 500) and attempt < 5
        if status != 200:
            logging.warning("APNs response %d, attempt %d", status, attempt)
        self.db.execute("UPDATE apple_alerts SET attempts=?,due=? WHERE job=?",
                        (attempt, now + 30 * 2 ** attempt if retry else None, job))
        return True

    def run(self):
        import httpx
        with httpx.Client(http2=True, timeout=10, trust_env=False) as client:
            while not self.stop.is_set():
                try:
                    if self.drain_one(client):
                        continue
                except Exception:
                    logging.warning("Unable to process pending APNs alerts")
                self.stop.wait(2)
