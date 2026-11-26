"""Server-side validation for the CloudGaming public forms."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from flask import abort
import requests


def site_key():
    return os.environ.get("PCG_TURNSTILE_SITE_KEY", "")


def require_challenge(data, action):
    if not site_key():
        return
    hostname = urlsplit(os.environ["APP_ORIGIN"]).hostname
    if hostname != "cloudgaming.ro":
        abort(403, "Completează formularul pe cloudgaming.ro.")
    token = data.get("cf-turnstile-response")
    if not isinstance(token, str) or not 1 <= len(token) <= 2048:
        abort(400, "Completează verificarea «Nu sunt robot».")
    try:
        secret = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "turnstile-secret").read_text().strip()
        if not secret:
            raise ValueError("Turnstile credential missing")
        response = requests.post("https://challenges.cloudflare.com/turnstile/v0/siteverify",
                                 data={"secret":secret,"response":token},timeout=5,allow_redirects=False)
        if response.status_code != 200:
            raise ValueError("Unexpected verification status")
        verdict = response.json()
    except (KeyError, OSError, ValueError, requests.RequestException):
        abort(503, "Verificarea «Nu sunt robot» este momentan indisponibilă. Încearcă din nou.")
    if (not isinstance(verdict,dict) or verdict.get("success") is not True
            or verdict.get("hostname") != hostname or verdict.get("action") != action):
        abort(400, "Verificarea «Nu sunt robot» nu a reușit. Încearcă din nou.")
