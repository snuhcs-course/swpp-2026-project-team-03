"""Verify the public mobile endpoint without an API key, uploads, or GPU work."""
import json
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener

BASE = "https://team3.swpp-2026-b.snu.ac.kr"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check():
    # Use the system trust store and hostname verification. A redirect could
    # silently break a mobile multipart POST even when a browser shows success.
    client = build_opener(NoRedirect())
    with client.open(BASE + "/health", timeout=10) as response:
        if response.status != 200 or json.load(response).get("ok") is not True:
            raise RuntimeError("Unexpected health response")
    try:
        with client.open(BASE + "/auth/options", timeout=10) as response:
            if "email_verification" not in json.load(response):
                raise RuntimeError("Unexpected auth options")
    except HTTPError as error:
        if error.code != 401:
            raise
        print("The server requires a ROCKY API key.")
    print("HTTPS health and auth routes verified.")


if __name__ == "__main__":
    check()
