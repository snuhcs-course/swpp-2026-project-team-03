"""Many requests at once share one SQLite connection (2026-12-05 beta check).

Before the fix, reads ran without the accounts lock: under load a valid token sometimes came back as no
user (the app got 401 and logged out) or the statement failed with sqlite3.InterfaceError (500).
Draft written with Claude (AI).
"""
import threading

from rocky_server.accounts import Accounts


def test_valid_token_stays_valid_while_other_threads_use_the_db(tmp_path):
    acc = Accounts(tmp_path / "accounts.db")
    user, token = acc.sign_up("a@example.com", "band2026", "에이", ["guitar"], device="phone-a")
    errors, misses = [], []

    def check():
        for _ in range(300):
            try:
                if acc.user_for_token(token) is None:
                    misses.append(1)
            except Exception as e:  # noqa: BLE001 - any error is the bug
                errors.append(repr(e))

    def write():
        for i in range(300):
            try:
                acc.save_request_times([(i, "GET", "/jobs/{job_id}", 200, 1.0)])
                acc.bands_of(user)
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))

    threads = [threading.Thread(target=check) for _ in range(6)] + [threading.Thread(target=write) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert misses == []
