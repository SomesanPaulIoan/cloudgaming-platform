"""Google OIDC authorization and verified identity, scoped to the public domain."""
import base64
from functools import partial
import hashlib
import os
from urllib.parse import urlencode


def enabled():
    return (os.environ.get("APP_ORIGIN") == "https://cloudgaming.ro"
            and bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET")))


def callback_url():
    return os.environ["APP_ORIGIN"] + "/auth/google/callback"


def authorization_url(state, nonce, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": os.environ["GOOGLE_CLIENT_ID"], "redirect_uri": callback_url(),
        "response_type": "code", "scope": "openid email", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })


def verified_identity(code, nonce, verifier):
    import requests
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token

    try:
        response = requests.post("https://oauth2.googleapis.com/token", timeout=8, allow_redirects=False, data={
            "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
            "client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
            "redirect_uri": callback_url(),
        })
        response.raise_for_status()
        claims = id_token.verify_oauth2_token(response.json()["id_token"], partial(Request(), timeout=5),
                                             os.environ["GOOGLE_CLIENT_ID"])
    except (requests.RequestException, GoogleAuthError, KeyError, ValueError, TypeError) as exc:
        raise ValueError("Autentificarea Google nu a putut fi validată.") from exc
    email = claims.get("email")
    subject = claims.get("sub")
    if (claims.get("nonce") != nonce or claims.get("email_verified") is not True
            or not isinstance(subject, str) or not 1 <= len(subject) <= 255
            or not isinstance(email, str)):
        raise ValueError("Identitatea Google nu este validă.")
    if not email.lower().endswith("@gmail.com") and not claims.get("hd"):
        raise ValueError("Pentru această adresă, trimite o cerere prin email.")
    return subject, email
