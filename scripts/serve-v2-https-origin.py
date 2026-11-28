"""Private v2 origin for allowlisted HTTPS paths on cloudgaming.ro."""
import os
from pathlib import Path
import re
import stat
import sys
from time import monotonic

from flask import request
import requests
from werkzeug.wrappers import Response
from werkzeug.serving import run_simple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(DATABASE_URL=f"dbname=postgres host={ROOT / 'runtime'} port=55442",
                  APP_ORIGIN="https://cloudgaming.ro", PCG_V2_QA="1", PCG_V2_WINDOWS_SEATS="1")

key_file = Path.home() / ".config/cloudgaming-v2/steam-api-key"
os.environ.pop("PCG_STEAM_WEB_API_KEY", None)
try:
    fd = os.open(key_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
except FileNotFoundError:
    pass
else:
    with os.fdopen(fd, "rb") as source:
        metadata = os.fstat(source.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise RuntimeError("Steam API credential must be a private regular file")
        value = source.read(128).strip()
    if not re.fullmatch(rb"[A-Fa-f0-9]{32}", value):
        raise RuntimeError("Steam API credential format invalid")
    os.environ["PCG_STEAM_WEB_API_KEY"] = value.decode("ascii")

from app import app, db, digest, login_cookie

ASSETS = {"/static/v2-catalog.css", "/static/v2-catalog.js", "/static/v2-steam-return.js", "/static/v2-windows-pilot.js"}
POST = {"/api/v2/steam/" + action for action in ("start", "verify", "unlink", "sync")}
POST.update({"/qa/catalog", "/qa/windows-signal", "/qa/windows-input"})


def error(environ, start_response, status):
    return Response({401: "Autentificare necesară pe CloudGaming.ro.", 404: "Indisponibil.",
                     503: "Serviciul QA nu este disponibil momentan."}[status],
                    status=status, headers={"Cache-Control": "no-store"})(environ, start_response)


def origin(environ, start_response):
    path, method = environ["PATH_INFO"], environ["REQUEST_METHOD"]
    if environ.get("HTTP_HOST") != "cloudgaming.ro":
        return error(environ, start_response, 404)
    if method in {"GET", "HEAD"} and (path in ASSETS or path == "/auth/steam/callback"):
        return app(environ, start_response)
    if not ((method in {"GET", "HEAD"} and path in {"/qa/catalog", "/qa/windows-pilot"}) or
            (method == "POST" and (path in POST or re.fullmatch(r"/api/v2/favorite/[0-9]{1,10}", path)))):
        return error(environ, start_response, 404)
    if path == "/qa/windows-input":
        environ["cloudgaming.input_arrived_at"] = monotonic()
    with app.request_context(environ):
        token = request.cookies.get(login_cookie(), "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return error(environ, start_response, 401)
        try:
            checked = requests.get("http://127.0.0.1:8883/api/profile",
                                   headers={"Host":"cloudgaming.ro"},
                                   cookies={login_cookie():token}, timeout=(1, 3), allow_redirects=False)
            if checked.status_code in {401, 403}:
                return error(environ, start_response, 401)
            if checked.status_code != 200:
                return error(environ, start_response, 503)
            identity = checked.json()
        except (ValueError, requests.RequestException):
            return error(environ, start_response, 503)
        if identity.get("admin") is not True or type(identity.get("id")) is not int:
            return error(environ, start_response, 404)
        # Store only a stable reference and the digest in the isolated database.
        # Access is verified against the live account on every request.
        with db() as conn:
            item = conn.execute("""INSERT INTO accounts(username,password,admin)
                VALUES (%s,'!',true) ON CONFLICT(username) DO UPDATE SET admin=true RETURNING id""",
                (f"live-qa-admin-{identity['id']}",)).fetchone()
            conn.execute("""INSERT INTO login_tokens VALUES (%s,%s,now()+interval '15 minutes')
                ON CONFLICT(token_hash) DO UPDATE SET expires_at=excluded.expires_at
                WHERE login_tokens.account_id=excluded.account_id""", (digest(token),item["id"]))
            conn.execute("DELETE FROM login_tokens WHERE expires_at<=now()")
    return app(environ, start_response)


def periodic_sync():
    from gaming_v2 import sync_account

    key = os.environ.get("PCG_STEAM_WEB_API_KEY")
    if not key:
        return
    with db() as conn:
        accounts = conn.execute("""SELECT l.account_id FROM v2_steam_links l
            JOIN accounts a ON a.id=l.account_id
            WHERE a.username LIKE 'live-qa-admin-%'
            AND (l.synced_at IS NULL OR l.synced_at<now()-interval '12 hours')
            AND (l.sync_requested_at IS NULL OR l.sync_requested_at<now()-interval '30 minutes')
            ORDER BY l.sync_requested_at NULLS FIRST LIMIT 10""").fetchall()
    for account in accounts:
        try:
            sync_account(account["account_id"], key)
        except (ValueError, RuntimeError, LookupError, requests.RequestException):
            # Provider exceptions may embed URLs containing the key.
            print("Steam periodic refresh failed; next interval will retry.", file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1:] == ["--sync"]:
        periodic_sync()
    else:
        run_simple("127.0.0.1", 18444, origin, threaded=True)
