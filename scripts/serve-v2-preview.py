"""Run the catalog preview on Rig 2 loopback against its isolated QA database."""
import os
from pathlib import Path
import re
import secrets
import sys

from flask import render_template
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.update(
    DATABASE_URL=f"dbname=postgres host={ROOT / 'runtime'} port=55442",
    APP_ORIGIN="http://127.0.0.1:18442",
    PCG_V2_QA="1",
)
# This preview has no access to provider integrations.
os.environ.pop("PCG_STEAM_WEB_API_KEY", None)
from app import app, db

GET = {"/", "/qa/catalog", "/health", "/static/v2-preview-login.js", "/static/v2-catalog.js",
       "/static/v2-catalog.css", "/static/art/gta-v-enhanced.jpg"}
POST = {"/api/login"}


def private_preview(environ, start_response):
    if environ.get("HTTP_HOST") != "127.0.0.1:18442":
        start_response("400 Bad Request", [("Content-Type", "text/plain"), ("Content-Length", "11")])
        return [b"Bad request"]
    path, method = environ["PATH_INFO"], environ["REQUEST_METHOD"]
    if path == "/" and method == "GET":
        with app.request_context(environ):
            response = app.make_response(render_template("v2-preview-login.html"))
            response.headers["Cache-Control"] = "no-store"
            return response(environ,start_response)
    if ((method in {"GET","HEAD"} and path in GET) or (method == "POST" and
            (path in POST or re.fullmatch(r"/api/v2/favorite/[0-9]{1,10}",path)))):
        return app(environ,start_response)
    start_response("404 Not Found",[("Content-Type","text/plain"),("Content-Length","9")])
    return [b"Not found"]


def bootstrap():
    credentials = ROOT / "runtime" / "v2-preview-login"
    if not credentials.exists():
        fd = os.open(credentials,os.O_WRONLY | os.O_CREAT | os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as output:
            output.write("preview@cloudgaming.invalid\n" + secrets.token_urlsafe(32) + "\n")
    email,password = credentials.read_text().splitlines()
    with db() as conn:
        conn.execute("""INSERT INTO accounts(username,email,password,admin,email_verified_at)
            VALUES ('windows-v2-preview',%s,%s,true,now())
            ON CONFLICT (username) DO UPDATE SET password=excluded.password""",
            (email,generate_password_hash(password)))


if __name__ == "__main__":
    from werkzeug.serving import run_simple
    bootstrap()
    run_simple("127.0.0.1",18442,private_preview,threaded=True)
