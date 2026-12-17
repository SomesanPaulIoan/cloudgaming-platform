import hashlib
import json
import math
import os
import re
import secrets
import scheduling
import smtplib
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, send_file
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from werkzeug.security import check_password_hash, generate_password_hash

from account_services import (
    CATALOG, TERMS_VERSION, enqueue_access_notification, enqueue_approval_notification,
    mail_enabled, normalize_email, normalize_phone, registration_enabled,
    send_password_reset, send_verification,
)
import game_vault
import google_accounts
import platform_config
import turnstile
import waitlist
import windows_customer_stream
import windows_developer
import windows_ipv4_proof
import windows_turn
import windows_games
import windows_turn
from staging_topology import RIG_SLOTS
from inventory import sample
from browser_sessions import catalog_capacity, catalog_walk_in_available, configured_pilot, compute_performance_available, gpu_available, lock_rig_capacity, public_pilot_enabled, ready, reserve, same_rig_scope, secure_origin, session_origin
from lifecycle import VOLUNTARY_STOP_REASON, settle, transition

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8192
PACKAGES = (2, 10, 50, 100)
PUBLIC_FREE_HOURS = 10
COMPUTE_PROFILES = {"standard": "4 vCPU · 16 GiB", "performance": "8 vCPU · 24 GiB"}


@app.context_processor
def static_asset_versions():
    versions = {}
    for name in ("gaming.js", "windows-player.js", "main.js",
                 "developer-session.js", "developer-access.js"):
        path = Path(app.static_folder) / name
        key = name.replace(".", "_").replace("-", "_") + "_version"
        try:
            versions[key] = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        except OSError:
            versions[key] = "missing"
    return versions


def available_packages():
    return PACKAGES


def public_free_remaining(conn, account):
    if os.environ.get("PCG_PUBLIC_GATEWAY") != "1":
        return None
    recent = conn.execute("""SELECT coalesce(sum(delta),0) AS seconds FROM ledger
        WHERE account_id=%s AND kind='CREDIT' AND reason LIKE 'Pachet gratuit%%'
          AND created_at>now()-interval '24 hours'""", (account,)).fetchone()["seconds"]
    return max(0, PUBLIC_FREE_HOURS * 3600 - recent)


def login_cookie():
    return "__Host-pcg-auth" if os.environ["APP_ORIGIN"].startswith("https://") else "gaming_auth"


def wait_cookie():
    return "__Host-pcg-wait" if os.environ["APP_ORIGIN"].startswith("https://") else "pcg_wait"


def db():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def developer_target():
    """Return the configured developer GPU only for explicitly allowed admins."""
    raw_accounts = os.environ.get("PCG_DEVELOPER_ACCOUNTS", "")
    try:
        accounts = {int(part) for part in raw_accounts.split(",") if part}
    except ValueError:
        accounts = set()
    rig = os.environ.get("PCG_DEVELOPER_RIG", "")
    gpu = os.environ.get("PCG_DEVELOPER_GPU", "")
    if (not g.account or not g.account.get("admin")
            or g.account.get("id") not in accounts
            or not re.fullmatch(r"rig[1-4]", rig)
            or not re.fullmatch(r"GPU-[0-9a-f-]{36}", gpu)):
        abort(403, "Developer Full Access este disponibil doar administratorilor autorizați.")
    return rig, gpu


def developer_slot_heartbeat(conn, rig, gpu, busy):
    # Developer slots never enter either commercial admission plane.
    conn.execute("""INSERT INTO windows_catalog_slots(
          rig,gpu,state,apps,detail,last_seen,policy)
        VALUES (%s,%s,%s,'{}','Developer Full Access',clock_timestamp(),'DEVELOPER')
        ON CONFLICT (rig,gpu) DO UPDATE SET state=excluded.state,
          detail=excluded.detail,last_seen=excluded.last_seen,policy='DEVELOPER'""",
        (rig, gpu, "busy" if busy else "idle"))
    conn.execute("""INSERT INTO browser_rigs(rig,gpu,available,heartbeat,windows_catalog)
        VALUES (%s,%s,false,clock_timestamp(),true)
        ON CONFLICT (rig,gpu) DO UPDATE SET available=excluded.available,
          heartbeat=excluded.heartbeat,windows_catalog=true""",
        (rig, gpu))
    conn.execute("""UPDATE browser_rigs
        SET available=false,heartbeat=clock_timestamp(),windows_catalog=true
        WHERE rig=%s AND gpu=%s""", (rig, gpu))


def balance(conn, account):
    return conn.execute("SELECT coalesce(sum(delta),0) AS seconds FROM ledger WHERE account_id=%s",
                        (account,)).fetchone()["seconds"]


def platform_settings(conn=None):
    if conn is not None:
        return platform_config.load(conn)
    try:
        with db() as owned:
            return platform_config.load(owned)
    except psycopg.Error:
        app.logger.warning("Platform settings unavailable; using fail-closed defaults")
        return {**platform_config.DEFAULTS, "updated_at": None}


def set_wait_session(conn, account, response):
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM account_wait_sessions WHERE expires_at<=now()")
    conn.execute("""INSERT INTO account_wait_sessions(token_hash,account_id,expires_at)
        VALUES (%s,%s,now()+interval '2 hours')""", (digest(token), account))
    response.set_cookie(wait_cookie(), token, max_age=7200, httponly=True,
                        secure=os.environ["APP_ORIGIN"].startswith("https://"),
                        samesite="Lax")
    return response


def access_state_response(state, message=None):
    redirects = {
        "EMAIL_UNVERIFIED": "/conectare",
        "PENDING_APPROVAL": "/asteptare",
        "APPROVED": "/cont#jocuri",
        "REJECTED": "/contact",
        "SUSPENDED": "/contact",
    }
    messages = {
        "EMAIL_UNVERIFIED": "Confirmă adresa din email înainte de conectare.",
        "PENDING_APPROVAL": "Adresa ta este confirmată. Contul așteaptă aprobarea administratorului.",
        "REJECTED": "Accesul asociat acestui cont nu a fost aprobat.",
        "SUSPENDED": "Accesul acestui cont este suspendat. Contactează echipa CloudGaming.ro.",
    }
    response = jsonify(error=message or messages.get(state, "Contul nu poate fi accesat."),
                       state=state, redirect=redirects.get(state))
    response.status_code = 403
    return response


def body():
    value = request.get_json()
    if not isinstance(value, dict):
        abort(400, "Obiect JSON necesar")
    return value


def email_credentials(data):
    email = normalize_email(data.get("email"))
    password = data.get("password")
    if not email or not isinstance(password, str) or not 12 <= len(password) <= 128:
        abort(400, "Introdu o adresă de email validă și o parolă de 12–128 de caractere.")
    return email, password


from commerce import WEBHOOK as COMMERCE_WEBHOOK, bp as commerce_blueprint, accepts_orders
from payment_providers import PACKAGE_PRICES_BANI

app.register_blueprint(commerce_blueprint)


@app.before_request
def authenticate():
    if request.path == "/api/windows-ipv4/prove" and request.method in ("GET", "HEAD"):
        return
    if request.path == "/intrare" and request.method in ("GET", "HEAD"):
        return
    if request.path == COMMERCE_WEBHOOK and request.method == "POST":
        return
    if request.path == "/internal/game-save" or request.path.startswith("/internal/rig-worker/"):
        return
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.headers.get("Origin") != os.environ["APP_ORIGIN"]:
        abort(403, "Origine invalidă")
    if request.path in {"/", "/cont", "/conectare", "/solicita-acces", "/creeaza-cont",
                        "/asteptare", "/verifica-email", "/health", "/api/login", "/api/register", "/api/confirm-email",
                        "/api/resend-email", "/api/password-reset/request", "/api/password-reset/confirm",
                        "/reseteaza-parola", "/api/catalog-availability", "/api/founder-pack", "/api/account-summary", "/api/contact", "/confirma-email", "/termeni",
                        "/confidentialitate", "/cookies", "/contact", "/robots.txt", "/sitemap.xml", "/api/google/start",
                        "/auth/google/callback", "/api/session-invite", "/intrare"} or request.path.startswith("/static/"):
        return
    if public_missing_page():
        return
    with db() as conn:
        g.account = conn.execute("""SELECT a.id, a.username, a.email, a.admin, a.access_state FROM accounts a
            JOIN login_tokens t ON t.account_id=a.id
            WHERE token_hash=%s AND expires_at>now()
              AND a.access_state='APPROVED'""",
            (digest(request.cookies.get(login_cookie(), "")),)).fetchone()
    if not g.account:
        abort(401, "Autentificare necesară")
    if request.path.startswith("/api/admin/") and not g.account["admin"]:
        abort(403, "Acces administrativ necesar")


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(409)
@app.errorhandler(429)
@app.errorhandler(503)
def error(exc):
    if exc.code == 404 and public_missing_page():
        return render_template("404.html"), 404
    return jsonify(error=exc.description), exc.code


@app.errorhandler(500)
def internal_error(_exc):
    return jsonify(error="Am întâmpinat o problemă temporară. Încearcă din nou peste câteva momente."), 500


def public_missing_page():
    return (request.method in {"GET", "HEAD"} and request.url_rule is None
            and not request.path.startswith(("/api/", "/internal/", "/gaming/", "/static/", "/s/"))
            and "text/html" in request.headers.get("Accept", "").lower()
            and request.accept_mimetypes["text/html"] > 0)


def public_site_origin():
    origin = os.environ.get("APP_ORIGIN", "")
    if origin == "https://cloudgaming.ro":
        return origin, True
    return "https://31.97.46.227", False


def public_catalog(conn):
    """Return only technically ready and commercially cleared titles."""
    rows = conn.execute("""
        SELECT app_id,state,commercial_authorized,free_to_play,cover_path
        FROM catalog_titles
        WHERE state='READY' AND commercial_authorized
        ORDER BY app_id
    """).fetchall()
    games = []
    for row in rows:
        if row["app_id"] not in windows_games.GAMES:
            continue
        item = windows_games.public_game(row["app_id"])
        item.update(catalog_state=row["state"],
                    free_to_play=row["free_to_play"],
                    cover_path=row["cover_path"])
        games.append(item)
    return games


def catalog_statuses(conn):
    return {
        row["app_id"]: row
        for row in conn.execute("""
            SELECT app_id,state,commercial_authorized,free_to_play,cover_path
            FROM catalog_titles
        """).fetchall()
    }


@app.template_global("footer_registration_open")
def application_open():
    if registration_enabled():
        return True
    return bool(platform_settings()["beta_registration_mode"])


@app.template_global()
def footer_year():
    return datetime.now(timezone.utc).year


@app.get("/")
def landing():
    origin, indexable = public_site_origin()
    games = []
    capacity = None
    model_counts = {}
    settings = {**platform_config.DEFAULTS, "updated_at": None}
    founder = {"enabled": False, "available": 0, "sold": 0, "limit": 100,
               "hours": 10, "price_amount": 2900, "regular_amount": 4000}
    hardware_order = ("rtx-5080", "rtx-4090", "rtx-4080")
    try:
        with db() as conn:
            settings = platform_config.load(conn)
            for row in conn.execute(f"SELECT model, count(*) AS count FROM gpu_inventory i WHERE {scheduling.commercial_rig_sql('i')} GROUP BY model"):
                model = row["model"].removeprefix("NVIDIA GeForce ").removesuffix(" SUPER").lower().replace(" ", "-")
                model_counts[model] = model_counts.get(model, 0) + row["count"]
            games = public_catalog(conn)
            capacity = catalog_capacity(conn, {})
            from commerce import founder_status
            founder = founder_status(conn)
    except (psycopg.Error, KeyError):
        app.logger.warning("Landing catalog is temporarily unavailable")
    specs = {gpu["id"]: gpu for gpu in CATALOG}
    hardware = [dict(specs[model], count=model_counts.get(model)) for model in hardware_order]
    return render_template("landing.html", catalog=hardware, games=games, capacity=capacity,
                           public_origin=origin, indexable=indexable, terms_version=TERMS_VERSION,
                           bookings_enabled=bookings_enabled(), registration_enabled=application_open(),
                           mail_configured=mail_enabled(), google_enabled=google_accounts.enabled(),
                           commercial_payments=accepts_orders(), commercial_sms=os.environ.get("PCG_COMMERCE_SMS")=="1",
                           package_prices=PACKAGE_PRICES_BANI, settings=settings,
                           founder=founder)


@app.get("/api/catalog-availability")
def catalog_availability():
    try:
        with db() as conn:
            builds = {
                app_id: windows_customer_stream.game_build(app_id, spec.build)
                for app_id, spec in windows_games.GAMES.items()
            }
            available = catalog_walk_in_available(
                conn, {app_id: build for app_id, build in builds.items() if build})
    except psycopg.Error:
        app.logger.warning("Live catalogue capacity is temporarily unavailable")
        return jsonify(available=None), 503, {"Cache-Control": "no-store"}
    return jsonify(available=available), 200, {"Cache-Control": "no-store"}


@app.get("/conectare")
@app.get("/solicita-acces")
@app.get("/creeaza-cont")
def account_entry():
    signup = request.path in {"/solicita-acces", "/creeaza-cont"}
    if signup and turnstile.site_key() and os.environ["APP_ORIGIN"] != "https://cloudgaming.ro":
        return redirect("https://cloudgaming.ro/creeaza-cont")
    settings = platform_settings()
    return render_template("landing-account.html", signup=signup,
                           turnstile_site_key=turnstile.site_key() if signup else "",
                           registration_enabled=settings["beta_registration_mode"] or registration_enabled(),
                           terms_version=TERMS_VERSION, mail_configured=mail_enabled(),
                           google_enabled=google_accounts.enabled(), settings=settings)


@app.get("/cont")
def index():
    founder = {"enabled": False, "available": 0, "sold": 0, "limit": 100,
               "hours": 10, "price_amount": 2900, "regular_amount": 4000}
    try:
        with db() as conn:
            from commerce import founder_status
            founder = founder_status(conn)
    except psycopg.Error:
        app.logger.warning("Founder Pack status unavailable")
    return render_template("index.html", dashboard=True, catalog=CATALOG, terms_version=TERMS_VERSION,
                           registration_enabled=application_open() and mail_enabled(), bookings_enabled=bookings_enabled(),
                           scheduling_enabled=scheduling.enabled(), public_admin=os.environ.get("PCG_PUBLIC_GATEWAY") == "1", packages=available_packages(),
                           free_hours_limit=PUBLIC_FREE_HOURS,
                           commercial_payments=accepts_orders(),
                           commercial_sms=os.environ.get("PCG_COMMERCE_SMS") == "1",
                           commercial_admin=os.environ.get("PCG_COMMERCE_GAME_ACCESS") == "1",
                           package_prices=PACKAGE_PRICES_BANI, settings=platform_settings(),
                           founder=founder)


@app.get("/robots.txt")
def robots():
    origin, indexable = public_site_origin()
    blocked = ("Disallow: /cont\nDisallow: /gaming/\nDisallow: /api/\nDisallow: /s/\n"
               "Disallow: /confirma-email\nDisallow: /asteptare\nDisallow: /verifica-email")
    directives = f"{blocked}\nSitemap: {origin}/sitemap.xml" if indexable else "Disallow: /"
    return Response(f"User-agent: *\n{directives}\n", mimetype="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    origin, indexable = public_site_origin()
    pages = "".join(f"<url><loc>{origin}{path}</loc></url>"
                    for path in ("/", "/termeni", "/confidentialitate", "/cookies", "/contact")) if indexable else ""
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{pages}</urlset>',
                    mimetype="application/xml")


@app.get("/health")
def health():
    with db() as conn:
        conn.execute("SELECT 1")
        monitor = conn.execute("""SELECT last_seen_at,
            last_seen_at>clock_timestamp()-interval '3 minutes' AS fresh
            FROM system_heartbeats WHERE name='alert-monitor'""").fetchone()
    return {
        "ok": True,
        "alert_monitor_ok": bool(monitor and monitor["fresh"]),
        "alert_monitor_last_seen": monitor["last_seen_at"].isoformat() if monitor else None,
    }


@app.get("/api/account-summary")
def account_summary():
    with db() as conn:
        account = conn.execute("""SELECT a.id,a.email,a.admin,a.access_state
            FROM accounts a JOIN login_tokens t ON t.account_id=a.id
            WHERE t.token_hash=%s AND t.expires_at>now()
              AND a.access_state='APPROVED'""",
            (digest(request.cookies.get(login_cookie(), "")),)).fetchone()
    response = jsonify(account=account)
    response.headers["Cache-Control"] = "no-store"
    return response


def public_login_admitted(identifier, scope="login"):
    # Every public request reaches Flask through a loopback proxy. Use
    # normalized account and aggregate buckets without trusting client IP headers.
    prefix = "" if scope == "login" else scope + ":"
    with db() as conn:
        conn.execute("""DELETE FROM public_login_limits
            WHERE period < floor(extract(epoch FROM now())/300)::bigint - 1""")
        for bucket, limit in ((prefix + "site", 60), (prefix + "id:" + digest(identifier), 8)):
            row = conn.execute("""INSERT INTO public_login_limits(bucket,period,attempts)
                VALUES (%s,floor(extract(epoch FROM now())/300)::bigint,1)
                ON CONFLICT (bucket,period) DO UPDATE SET attempts=public_login_limits.attempts+1
                WHERE public_login_limits.attempts < %s RETURNING attempts""", (bucket, limit)).fetchone()
            if not row:
                return False
    return True


@app.post("/api/login")
def login():
    email, password = email_credentials(body())
    if os.environ.get("PCG_PUBLIC_GATEWAY") == "1" and not public_login_admitted(email):
        abort(429, "Prea multe încercări. Încearcă din nou în câteva minute.")
    with db() as conn:
        account = conn.execute("""SELECT id,password,email_verified_at,access_state FROM accounts WHERE email=%s FOR SHARE""",
                               (email,)).fetchone()
        if not account or not check_password_hash(account["password"], password):
            abort(401, "Date de conectare invalide")
        if account["access_state"] != "APPROVED":
            response = access_state_response(account["access_state"])
            if account["access_state"] == "PENDING_APPROVAL":
                set_wait_session(conn, account["id"], response)
            return response
        return authenticated_response(conn, account["id"], jsonify(ok=True))


def require_approved_access(conn, account):
    status = account["access_status"] if isinstance(account, dict) else account
    if status == "APPROVED":
        return
    if status == "SUSPENDED":
        abort(403, "Contul tău este suspendat. Contactează echipa CloudGaming.ro.")
    if status == "REJECTED":
        abort(403, "Cererea de acces nu a fost aprobată. Poți contacta echipa pentru clarificări.")
    abort(403, "Contul tău a fost creat. Îl verificăm, iar imediat ce este aprobat vei primi un email și vei avea acces complet la CloudGaming.ro.")


def authenticated_response(conn, account, response):
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM login_tokens WHERE expires_at<=now()")
    conn.execute("INSERT INTO login_tokens VALUES (%s,%s, now()+interval '12 hours')",
                 (digest(token), account))
    response.set_cookie(login_cookie(), token, max_age=43200, httponly=True,
                        secure=os.environ["APP_ORIGIN"].startswith("https://"), samesite="Strict")
    return response


def application_message(data):
    if data.get("terms") != TERMS_VERSION:
        abort(400, "Acceptă versiunea actuală a termenilor.")
    return None


@app.post("/api/register")
def register():
    if not application_open():
        abort(403, "Înscrierea este închisă.")
    data = body()
    email, password = email_credentials(data)
    if password != data.get("password_confirmation"):
        abort(400, "Parolele trebuie să coincidă.")
    message = application_message(data)
    settings = platform_settings()
    phone = normalize_phone(data.get("phone"))
    if settings["require_phone_number"] and not phone:
        abort(400, "Introdu un număr de telefon valid, inclusiv prefixul internațional.")
    if not settings["require_phone_number"]:
        phone = None
    if not public_login_admitted(email, "application"):
        abort(429, "Prea multe cereri. Încearcă din nou peste câteva minute.")
    turnstile.require_challenge(data,"register")
    with db() as conn:
        account = conn.execute("""INSERT INTO accounts(
              username,password,email,phone_number,terms_version,terms_accepted_at,
              access_state,access_status)
            VALUES (%s,%s,%s,%s,%s,now(),'EMAIL_UNVERIFIED','PENDING')
            ON CONFLICT (email) DO NOTHING RETURNING id""",
            ("email-" + uuid4().hex, generate_password_hash(password), email, phone, TERMS_VERSION)).fetchone()
        if account:
            conn.execute("INSERT INTO account_access_requests(account_id,message) VALUES (%s,%s)",
                         (account["id"], message))
        else:
            abort(409, "Există deja un cont cu această adresă de email.")
    status = deliver_verification(account, email)
    response = jsonify(ok=True, redirect="/verifica-email", email_status=status)
    with db() as conn:
        set_wait_session(conn, account["id"], response)
    return response, 202


def deliver_verification(account, email):
    if not mail_enabled():
        return "pending"
    if account:
        from werkzeug.exceptions import ServiceUnavailable
        try:
            with db() as conn:
                issue_verification(conn, account["id"], email)
        except ServiceUnavailable:
            return "retry"
    return "configured"


GOOGLE_STATE_COOKIE = "__Host-pcg-google"


@app.post("/api/google/start")
def google_start():
    if not google_accounts.enabled():
        abort(404)
    data = body()
    signup = data.get("signup") is True
    if signup:
        abort(400, "Creează contul cu formularul de înregistrare pentru a furniza datele necesare.")
    if signup and not application_open():
        abort(403, "Înscrierea este închisă.")
    message = application_message(data) if signup else None
    if not public_login_admitted("google", "oauth"):
        abort(429, "Prea multe încercări. Încearcă din nou peste câteva minute.")
    if signup:
        turnstile.require_challenge(data,"register")
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    with db() as conn:
        conn.execute("DELETE FROM account_google_attempts WHERE expires_at <= now()")
        conn.execute("""INSERT INTO account_google_attempts(state_hash,nonce,verifier,message,terms_version)
            VALUES (%s,%s,%s,%s,%s)""", (digest(state), nonce, verifier, message, TERMS_VERSION if signup else None))
    response = jsonify(url=google_accounts.authorization_url(state, nonce, verifier))
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(GOOGLE_STATE_COOKIE, state, max_age=600, secure=True, httponly=True, samesite="Lax")
    return response


@app.get("/auth/google/callback")
def google_callback():
    if not google_accounts.enabled():
        abort(404)

    def finish(message, destination=None, conn=None, account=None):
        response = (redirect(destination, 303) if destination else
                    app.make_response(render_template("public.html", page="google", google_message=message)))
        response.headers["Cache-Control"] = "no-store"
        response.delete_cookie(GOOGLE_STATE_COOKIE, secure=True, httponly=True, samesite="Lax")
        return authenticated_response(conn, account, response) if destination else response

    state = request.args.get("state", "")
    cookie = request.cookies.get(GOOGLE_STATE_COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", state) or not secrets.compare_digest(state, cookie):
        return finish("Cererea Google a expirat. Reîncearcă de pe pagina de conectare.")
    with db() as conn:
        attempt = conn.execute("""DELETE FROM account_google_attempts WHERE state_hash=%s AND expires_at>now()
                                 RETURNING nonce,verifier,message,terms_version""", (digest(state),)).fetchone()
    code = request.args.get("code", "")
    if not attempt or request.args.get("error") or not 1 <= len(code) <= 2048:
        return finish("Conectarea cu Google a fost anulată sau a expirat.")
    try:
        subject, address = google_accounts.verified_identity(code, attempt["nonce"], attempt["verifier"])
    except ValueError as exc:
        return finish(str(exc))
    email = normalize_email(address)
    if not email:
        return finish("Google nu a furnizat o adresă de email validă.")
    with db() as conn:
        identity = conn.execute("""SELECT account_id FROM account_identities
                                   WHERE provider='google' AND subject=%s""", (subject,)).fetchone()
        if not identity:
            if attempt["message"] is None or not application_open() or attempt["terms_version"] != TERMS_VERSION:
                return finish("Trimite mai întâi o solicitare de acces cu Google.")
            identity = conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at,
                terms_version,terms_accepted_at) VALUES (%s,'!',%s,now(),%s,now())
                ON CONFLICT (email) DO NOTHING RETURNING id AS account_id""",
                ("google-" + uuid4().hex, email, attempt["terms_version"])).fetchone()
            if not identity:
                return finish("Pentru această adresă există deja un cont. Folosește metoda folosită la înscriere.")
            conn.execute("INSERT INTO account_identities(provider,subject,account_id) VALUES ('google',%s,%s)",
                         (subject, identity["account_id"]))
            conn.execute("INSERT INTO account_access_requests(account_id,message) VALUES (%s,%s)",
                         (identity["account_id"], attempt["message"]))
            enqueue_access_notification(conn, identity["account_id"])
        account = identity["account_id"]
        access_state = conn.execute("SELECT access_state FROM accounts WHERE id=%s",
                                    (account,)).fetchone()["access_state"]
        if access_state != "APPROVED":
            response = finish(None, "/asteptare") if access_state == "PENDING_APPROVAL" else access_state_response(access_state)
            if access_state == "PENDING_APPROVAL":
                set_wait_session(conn, account, response)
            return response
        return finish(None, "/cont#jocuri", conn, account)


@app.get("/api/access-review")
def access_review():
    selected = request.args.get("state", "")
    if selected not in {"EMAIL_UNVERIFIED", "PENDING_APPROVAL", "APPROVED", "REJECTED", "SUSPENDED"}:
        selected = None
    with db() as conn:
        if not g.account["admin"]:
            abort(403, "Nu ai dreptul să verifici cereri de acces.")
        counts = conn.execute("""SELECT
            count(*) FILTER (WHERE access_state='EMAIL_UNVERIFIED') AS email_unverified,
            count(*) FILTER (WHERE access_state='PENDING_APPROVAL') AS pending_approval,
            count(*) FILTER (WHERE access_state='APPROVED') AS approved,
            count(*) FILTER (WHERE access_state='REJECTED') AS rejected,
            count(*) FILTER (WHERE access_state='SUSPENDED') AS suspended
            FROM accounts WHERE NOT admin""").fetchone()
        rows = conn.execute("""SELECT a.id,a.email,a.phone_number,a.created_at,
              a.access_state,a.access_updated_at,a.email_verified_at,
              a.rejection_reason,a.suspension_reason,
              r.requested_at,r.approved_at AS request_approved_at,
              n.sent_at AS approval_email_sent_at,n.attempts AS approval_email_attempts,
              CASE WHEN n.sent_at IS NOT NULL THEN 'SENT'
                   WHEN n.account_id IS NOT NULL THEN 'PENDING' ELSE NULL END AS approval_email_state
            FROM accounts a
            LEFT JOIN account_access_requests r ON r.account_id=a.id
            LEFT JOIN account_approved_notifications n ON n.account_id=a.id
            WHERE NOT a.admin AND (%s::text IS NULL OR a.access_state=%s)
            ORDER BY CASE a.access_state
                WHEN 'PENDING_APPROVAL' THEN 0 WHEN 'EMAIL_UNVERIFIED' THEN 1
                WHEN 'APPROVED' THEN 2 WHEN 'REJECTED' THEN 3 ELSE 4 END,
                COALESCE(r.requested_at,a.created_at) DESC LIMIT 200""",
            (selected, selected)).fetchall()
        return jsonify(counts=counts, requests=rows, selected=selected)


@app.post("/api/access-review/<int:account>/approve")
def approve_access(account):
    return review_account(account, "APPROVE")


@app.post("/api/access-review/<int:account>/reject")
def reject_access(account):
    return review_account(account, "REJECT", body().get("reason"))


@app.post("/api/access-review/<int:account>/suspend")
def suspend_access(account):
    return review_account(account, "SUSPEND", body().get("reason"))


@app.post("/api/access-review/<int:account>/restore")
def restore_access(account):
    return review_account(account, "RESTORE")


@app.post("/api/access-review/<int:account>/resend")
def resend_access_email(account):
    return review_account(account, "RESEND_APPROVAL_EMAIL")


def review_account(account, action, reason=None):
    if not 1 <= account < 2**63:
        abort(400, "Cont invalid.")
    if not g.account["admin"]:
        abort(403, "Nu ai dreptul să modifici cereri de acces.")
    reason = reason.strip()[:500] if isinstance(reason, str) and reason.strip() else None
    with db() as conn:
        row = conn.execute("""SELECT id,email,email_verified_at,access_state,access_status
            FROM accounts WHERE id=%s AND NOT admin FOR UPDATE""", (account,)).fetchone()
        if not row:
            abort(404, "Contul nu există.")
        state, legacy = row["access_state"], row["access_status"]
        if action == "APPROVE":
            if not row["email_verified_at"]:
                abort(409, "Adresa de email nu este confirmată.")
            if state not in {"PENDING_APPROVAL", "APPROVED"}:
                abort(409, "Doar conturile cu email confirmat și în așteptare pot fi aprobate.")
            if state != "APPROVED":
                conn.execute("""UPDATE accounts SET access_state='APPROVED',access_status='APPROVED',
                    access_updated_at=now(),approved_at=coalesce(approved_at,now()),
                    approved_by=%s,access_decided_at=now(),access_decided_by=%s,
                    access_reason='Aprobat de administrator',
                    rejected_at=NULL,rejected_by=NULL,rejection_reason=NULL,
                    suspended_at=NULL,suspended_by=NULL,suspension_reason=NULL WHERE id=%s""",
                    (g.account["id"], g.account["id"], account))
                conn.execute("""INSERT INTO account_access_status_audit
                    (account_id,previous_status,status,reason,decided_by)
                    VALUES (%s,%s,'APPROVED','Aprobat de administrator',%s)""",
                    (account, legacy, g.account["id"]))
                conn.execute("""UPDATE account_access_requests SET approved_at=coalesce(approved_at,now()),
                    approved_by=coalesce(approved_by,%s),updated_at=now() WHERE account_id=%s""",
                    (g.account["id"], account))
            enqueue_approval_notification(conn, account)
        elif action == "REJECT":
            conn.execute("""UPDATE accounts SET access_state='REJECTED',access_status='REJECTED',
                access_updated_at=now(),rejected_at=now(),rejected_by=%s,rejection_reason=%s,
                access_decided_at=now(),access_decided_by=%s,access_reason=%s,
                approved_at=NULL,approved_by=NULL,suspended_at=NULL,suspended_by=NULL,
                suspension_reason=NULL WHERE id=%s""",
                (g.account["id"], reason, g.account["id"], reason, account))
            conn.execute("""UPDATE account_access_requests SET rejected_at=now(),rejected_by=%s,
                rejection_reason=%s,updated_at=now() WHERE account_id=%s""",
                (g.account["id"], reason, account))
        elif action == "SUSPEND":
            if state != "APPROVED":
                abort(409, "Poți suspenda doar un cont aprobat.")
            conn.execute("""UPDATE accounts SET access_state='SUSPENDED',access_status='SUSPENDED',
                access_updated_at=now(),suspended_at=now(),suspended_by=%s,suspension_reason=%s,
                access_decided_at=now(),access_decided_by=%s,access_reason=%s WHERE id=%s""",
                (g.account["id"], reason, g.account["id"], reason, account))
            conn.execute("DELETE FROM login_tokens WHERE account_id=%s", (account,))
        elif action == "RESTORE":
            if state != "SUSPENDED":
                abort(409, "Contul nu este suspendat.")
            conn.execute("""UPDATE accounts SET access_state='APPROVED',access_status='APPROVED',
                access_updated_at=now(),suspended_at=NULL,suspended_by=NULL,suspension_reason=NULL
                WHERE id=%s""", (account,))
        elif action == "RESEND_APPROVAL_EMAIL":
            if state != "APPROVED":
                abort(409, "Emailul de acceptare se poate retrimite doar unui cont aprobat.")
            conn.execute("""INSERT INTO account_approved_notifications(account_id,next_attempt_at)
                VALUES (%s,now()) ON CONFLICT (account_id) DO UPDATE SET
                  sent_at=NULL,attempts=0,next_attempt_at=now()""", (account,))
        else:
            abort(400, "Acțiune administrativă invalidă.")
        conn.execute("""INSERT INTO account_admin_audit(account_id,actor_account_id,action,detail)
            VALUES (%s,%s,%s,%s)""", (account, g.account["id"], action, Jsonb({"reason": reason})))
    return {"ok": True, "state": "APPROVED" if action in {"APPROVE", "RESTORE"} else
            "REJECTED" if action == "REJECT" else "SUSPENDED" if action == "SUSPEND" else "APPROVED",
            "email_state": "queued" if action in {"APPROVE", "RESEND_APPROVAL_EMAIL"} else None}


@app.get("/api/admin/access-settings")
def access_settings():
    with db() as conn:
        return jsonify(platform_config.load(conn))


@app.post("/api/admin/access-settings")
def update_access_settings():
    with db() as conn:
        before = platform_config.load(conn)
        try:
            row = platform_config.update(conn, g.account["id"], body())
        except ValueError as exc:
            abort(400, str(exc))
        platform_config.audit(conn, g.account["id"], before, dict(row))
        return jsonify(platform_config.load(conn))


@app.post("/api/access-review/approve")
def approve_access_bulk():
    if not g.account["admin"]:
        abort(403, "Nu ai dreptul să aprobi cereri de acces.")
    accounts = body().get("accounts")
    if (not isinstance(accounts, list) or not 1 <= len(accounts) <= 100
            or any(type(item) is not int or not 1 <= item < 2**63 for item in accounts)):
        abort(400, "Selectează între 1 și 100 de conturi valide.")
    with db() as conn:
        approved = approve_accounts(conn, list(dict.fromkeys(accounts)), g.account["id"])
    return {"ok": True, "approved": approved, "count": len(approved)}


@app.get("/api/admin/account-history/<int:account>")
def account_history(account):
    with db() as conn:
        account_row = conn.execute("""SELECT id,email,access_status,access_decided_at,
            access_reason FROM accounts WHERE id=%s""", (account,)).fetchone()
        if not account_row:
            abort(404, "Cont inexistent.")
        history = conn.execute("""SELECT previous_status,status,reason,decided_by,decided_at
            FROM account_access_status_audit WHERE account_id=%s ORDER BY decided_at DESC""",
            (account,)).fetchall()
    return {"account": account_row, "history": history}


def approve_accounts(conn, accounts, administrator):
    placeholders = ",".join(["%s"] * len(accounts))
    rows = conn.execute(f"""SELECT a.id,a.access_status,a.access_state FROM accounts a
        LEFT JOIN account_access_requests r ON r.account_id=a.id
        WHERE a.id IN ({placeholders}) AND a.access_state='PENDING_APPROVAL'
          AND a.email_verified_at IS NOT NULL FOR UPDATE OF a""", accounts).fetchall()
    approved = []
    for row in rows:
        conn.execute("""UPDATE accounts SET access_status='APPROVED',access_state='APPROVED',
            access_decided_at=clock_timestamp(),access_updated_at=clock_timestamp(),
            access_decided_by=%s,access_reason='Aprobat de administrator' WHERE id=%s""",
            (administrator, row["id"]))
        conn.execute("""UPDATE account_access_requests SET approved_at=coalesce(approved_at,clock_timestamp()),
            approved_by=coalesce(approved_by,%s) WHERE account_id=%s""", (administrator, row["id"]))
        conn.execute("""INSERT INTO account_access_status_audit
            (account_id,previous_status,status,reason,decided_by)
            VALUES (%s,%s,'APPROVED','Aprobat de administrator',%s)""",
            (row["id"], row["access_status"], administrator))
        enqueue_approval_notification(conn, row["id"])
        approved.append(row["id"])
    return approved


def issue_verification(conn, account, email):
    token = secrets.token_urlsafe(32)
    changed = conn.execute("""INSERT INTO account_email_verifications(account_id,token_hash,expires_at)
        VALUES (%s,%s,now()+interval '24 hours')
        ON CONFLICT (account_id) DO UPDATE SET token_hash=excluded.token_hash,
          expires_at=excluded.expires_at,sent_at=excluded.sent_at
        WHERE account_email_verifications.sent_at < now()-interval '2 minutes'
        RETURNING account_id""", (account, digest(token))).fetchone()
    if changed:
        try:
            send_verification(email, token)
        except (OSError, smtplib.SMTPException, ValueError, KeyError):
            abort(503, "Emailul nu a putut fi trimis. Încearcă din nou mai târziu.")


@app.post("/api/resend-email")
def resend_email():
    email = normalize_email(body().get("email"))
    if not email:
        abort(400, "Introdu o adresă de email validă.")
    if not mail_enabled():
        abort(503, "Confirmarea prin email nu este încă disponibilă.")
    if not public_login_admitted(email, "resend"):
        abort(429, "Prea multe încercări. Încearcă din nou peste câteva minute.")
    with db() as conn:
        account = conn.execute("""SELECT id FROM accounts WHERE email=%s AND email_verified_at IS NULL
            FOR UPDATE""", (email,)).fetchone()
        if account:
            issue_verification(conn, account["id"], email)
    return {"ok": True}, 202


@app.post("/api/confirm-email")
def confirm_email():
    data = body()
    token = data.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        abort(400, "Link invalid sau expirat.")
    with db() as conn:
        settings = platform_config.load(conn)
        record = conn.execute("""SELECT a.id,a.password,a.access_status FROM accounts a JOIN account_email_verifications v ON v.account_id=a.id
            WHERE v.token_hash=%s AND v.expires_at>now() AND a.email_verified_at IS NULL FOR UPDATE OF a""",
            (digest(token),)).fetchone()
        if not record:
            abort(400, "Link invalid sau expirat. Cere un email nou din pagina de confirmare.")
        if not conn.execute("""DELETE FROM account_email_verifications
            WHERE account_id=%s AND token_hash=%s AND expires_at>now() RETURNING account_id""",
            (record["id"], digest(token))).fetchone():
            abort(400, "Link invalid sau expirat.")
        state = "PENDING_APPROVAL" if settings["require_manual_approval"] else "APPROVED"
        legacy = "PENDING" if state == "PENDING_APPROVAL" else "APPROVED"
        conn.execute("""UPDATE accounts SET email_verified_at=now(),access_state=%s,
            access_status=%s,access_updated_at=now(),
            approved_at=CASE WHEN %s='APPROVED' THEN now() ELSE approved_at END,
            access_decided_at=CASE WHEN %s='APPROVED' THEN now() ELSE access_decided_at END
            WHERE id=%s""", (state, legacy, state, state, record["id"]))
        pending = state == "PENDING_APPROVAL"
        if pending:
            enqueue_access_notification(conn, record["id"])
        else:
            enqueue_approval_notification(conn, record["id"])
    response = jsonify(ok=True, pending_approval=bool(pending),
                       redirect="/asteptare" if pending else "/cont#jocuri")
    with db() as conn:
        set_wait_session(conn, record["id"], response)
    return response


@app.get("/reseteaza-parola")
def reset_password_page():
    response = app.make_response(render_template("public.html", page="password-reset"))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/password-reset/request")
def request_password_reset():
    email = normalize_email(body().get("email"))
    if not email:
        abort(400, "Introdu o adresă de email validă.")
    if not mail_enabled():
        abort(503, "Resetarea prin email este momentan indisponibilă.")
    if not public_login_admitted(email, "password-reset"):
        abort(429, "Prea multe încercări. Încearcă din nou peste câteva minute.")
    token = secrets.token_urlsafe(32)
    token_hash = digest(token)
    with db() as conn:
        changed = conn.execute("""INSERT INTO account_password_resets(account_id,token_hash,expires_at)
            SELECT id,%s,now()+interval '30 minutes' FROM accounts
            WHERE email=%s AND email_verified_at IS NOT NULL
            ON CONFLICT (account_id) DO UPDATE SET token_hash=excluded.token_hash,
              expires_at=excluded.expires_at,sent_at=excluded.sent_at
            WHERE account_password_resets.sent_at < now()-interval '2 minutes'
            RETURNING account_id""", (token_hash, email)).fetchone()
    if changed:
        try:
            send_password_reset(email, token)
        except (OSError, smtplib.SMTPException, ValueError, KeyError):
            app.logger.warning("Password reset email delivery failed")
            with db() as conn:
                conn.execute("DELETE FROM account_password_resets WHERE token_hash=%s", (token_hash,))
    return {"ok": True}, 202


@app.post("/api/password-reset/confirm")
def confirm_password_reset():
    data = body()
    token, password = data.get("token"), data.get("password")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        abort(400, "Link invalid sau expirat.")
    if not isinstance(password, str) or not 12 <= len(password) <= 128 or password != data.get("password_confirmation"):
        abort(400, "Parolele trebuie să coincidă și să aibă între 12 și 128 de caractere.")
    token_hash = digest(token)
    with db() as conn:
        row = conn.execute("""SELECT a.id FROM accounts a JOIN account_password_resets r ON r.account_id=a.id
            WHERE r.token_hash=%s AND r.expires_at>now() FOR UPDATE OF a""", (token_hash,)).fetchone()
        if not row or not conn.execute("""DELETE FROM account_password_resets
            WHERE account_id=%s AND token_hash=%s AND expires_at>now() RETURNING account_id""",
            (row["id"], token_hash)).fetchone():
            abort(400, "Link invalid sau expirat.")
        conn.execute("UPDATE accounts SET password=%s WHERE id=%s",
                     (generate_password_hash(password), row["id"]))
        conn.execute("DELETE FROM login_tokens WHERE account_id=%s", (row["id"],))
    return {"ok": True}


def wait_account():
    token = request.cookies.get(wait_cookie(), "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    with db() as conn:
        return conn.execute("""SELECT a.id,a.email,a.access_state
            FROM account_wait_sessions w JOIN accounts a ON a.id=w.account_id
            WHERE w.token_hash=%s AND w.expires_at>now()""", (digest(token),)).fetchone()


@app.get("/verifica-email")
def verify_email_page():
    account = wait_account()
    response = app.make_response(render_template("account-lifecycle.html", page="verify",
        account=account, email=account["email"] if account else None))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/asteptare")
def approval_waiting_page():
    account = wait_account()
    if account and account["access_state"] == "APPROVED":
        return redirect("/cont#jocuri", 303)
    response = app.make_response(render_template("account-lifecycle.html", page="waiting",
        account=account, email=account["email"] if account else None))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/confirma-email")
def confirm_page():
    token = request.args.get("token", "")
    status = "invalid"
    if re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        with db() as conn:
            if conn.execute("""SELECT 1 FROM account_email_verifications
                WHERE token_hash=%s AND expires_at>now()""", (digest(token),)).fetchone():
                status = "ready"
    response = app.make_response(render_template("account-lifecycle.html", page="confirm",
        token=token, confirm_status=status))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/termeni")
@app.get("/confidentialitate")
@app.get("/cookies")
@app.get("/contact")
def public_page():
    contact_page = request.path == "/contact"
    if contact_page and turnstile.site_key() and os.environ["APP_ORIGIN"] != "https://cloudgaming.ro":
        return redirect("https://cloudgaming.ro/contact")
    origin, indexable = public_site_origin()
    return render_template("public.html", page=request.path[1:], terms_version=TERMS_VERSION,
                           turnstile_site_key=turnstile.site_key() if contact_page else "",
                           commercial_payments=accepts_orders(),
                           public_origin=origin, indexable=indexable)


@app.post("/api/contact")
def contact():
    data = body()
    email = normalize_email(data.get("email"))
    message = data.get("message")
    if not email or not isinstance(message, str) or not 10 <= len(message.strip()) <= 3000:
        abort(400, "Adaugă o adresă validă și un mesaj de 10–3.000 de caractere.")
    turnstile.require_challenge(data,"contact")
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("contact:" + email,))
        if conn.execute("""SELECT 1 FROM contact_messages WHERE email=%s
            AND created_at>now()-interval '1 minute'""", (email,)).fetchone():
            abort(429, "Așteaptă un minut înainte de următorul mesaj.")
        conn.execute("INSERT INTO contact_messages(email,message) VALUES (%s,%s)", (email, message.strip()))
    return {"ok": True}, 201


@app.get("/api/admin/contact")
def admin_contact():
    with db() as conn:
        return jsonify(conn.execute("""SELECT id,email,message,created_at FROM contact_messages
            ORDER BY created_at DESC,id DESC LIMIT 50""").fetchall())


@app.post("/api/logout")
def logout():
    pilot = hostinger_pilot()
    with db() as conn:
        multi_rigs = list(scheduling.parallel_rigs())
        if pilot or multi_rigs:
            rows = conn.execute("""SELECT id FROM sessions
                WHERE account_id=%s AND (id=%s OR rig=ANY(%s::text[]))
                  AND state NOT IN ('STOPPING','CLEANING','COMPLETED','FAILED')
                FOR UPDATE""", (g.account["id"], pilot[0] if pilot else None, multi_rigs)).fetchall()
            for row in rows:
                transition(conn, row["id"], "STOPPING", reason="Sesiune închisă la deconectare")
        conn.execute("DELETE FROM login_tokens WHERE token_hash=%s",
                     (digest(request.cookies.get(login_cookie(), "")),))
    response = jsonify(ok=True)
    response.delete_cookie(login_cookie(), secure=os.environ["APP_ORIGIN"].startswith("https://"))
    return response


def hostinger_pilot():
    sockets = os.environ.get("STREAM_SOCKETS")
    session = configured_pilot(sockets)
    if (session and g.account["username"] == game_vault.PILOT_ACCOUNT
            and os.environ.get("APP_ORIGIN") == "https://31.97.46.227"
            and public_pilot_enabled(os.environ["APP_ORIGIN"],
                                     os.environ.get("PCG_PUBLIC_WEBRTC_PILOT"), session)):
        return session, Path(sockets) / f"{session}.start"
    return None


@app.post("/api/webrtc-test/play")
def start_hostinger_pilot():
    pilot = hostinger_pilot()
    if not pilot:
        abort(404)
    session, path = pilot
    with db() as conn:
        active = conn.execute("""SELECT id FROM sessions WHERE account_id=%s
            AND state NOT IN ('COMPLETED','FAILED')""", (g.account["id"],)).fetchone()
        if active and active["id"] != session:
            abort(409, "Încheie mai întâi sesiunea activă.")
        if balance(conn, g.account["id"]) <= 0:
            abort(409, "Adaugă timp înainte de a porni sesiunea.")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
    except FileExistsError:
        pass
    return {"id": str(session)}, 202


@app.get("/api/profile")
def profile():
    with db() as conn:
        disk = conn.execute("""SELECT b.guest_disk_available AS available,b.guest_disk_checked_at AS checked_at
            FROM browser_streams b JOIN sessions s ON s.id=b.session_id
            WHERE s.account_id=%s AND b.guest_disk_checked_at IS NOT NULL
            ORDER BY b.guest_disk_checked_at DESC LIMIT 1""", (g.account["id"],)).fetchone()
        seconds = balance(conn, g.account["id"])
        bookable = scheduling.booking_balance(conn, g.account["id"], seconds) if scheduling.enabled() else seconds
        steam_setup = windows_customer_stream.persistent_account(conn, g.account["id"])
        steam_verified = conn.execute("""SELECT 1 FROM sessions s
            JOIN windows_customer_streams w ON w.session_id=s.id
            WHERE s.account_id=%s AND s.game_app_id=%s AND
                (s.ready_at IS NOT NULL OR (s.state='COMPLETED'
                 AND s.start_request_payload->>'windows_mode'='setup'))
            LIMIT 1""", (g.account["id"], game_vault.APP_ID)).fetchone() if steam_setup else None
        phone = conn.execute("SELECT phone_number FROM accounts WHERE id=%s",
                             (g.account["id"],)).fetchone()["phone_number"]
        try:
            founding = conn.execute("""SELECT slot_no,awarded_at FROM founder_pack_awards
                WHERE account_id=%s AND revoked_at IS NULL""", (g.account["id"],)).fetchone()
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            founding = None
        return {"id": g.account["id"], "email": g.account["email"], "phone": phone,
                "admin": g.account["admin"], "founding_member": bool(founding),
                "founding_member_since": founding["awarded_at"] if founding else None,
                "seconds": seconds, "bookable_seconds": bookable, "packages": available_packages(),
                "free_package_remaining": public_free_remaining(conn, g.account["id"]),
                "gpu_available": gpu_available(conn), "performance_available": compute_performance_available(conn),
                "steam_import": False, "machine_disk": disk,
                "game_access": any(windows_customer_stream.private_slots(conn, g.account["id"], app)
                                   for app in (271590, 3240220, 730)),
                "gta_pilot": any(windows_customer_stream.private_slots(conn, g.account["id"], app)
                                 for app in (271590, 3240220, 730)),
                "steam_setup": steam_setup, "steam_verified": steam_verified is not None,
                "webrtc_test_available": bool(hostinger_pilot())}


def gpu_inventory(conn):
    return conn.execute(f"""SELECT i.rig,i.gpu,i.pci_bdf,i.model,i.last_audited_at, r.rig IS NOT NULL AND (i.boot_vga IS DISTINCT FROM true OR r.boot_passthrough_validated)
                AND {scheduling.commercial_rig_sql('i')}
                AND (r.rig<>'rig1' OR (r.available AND r.heartbeat>clock_timestamp()-interval '20 seconds')) AS bookable,
            i.boot_vga,i.iommu_group,
            COALESCE(r.heartbeat > clock_timestamp()-interval '20 seconds', false) AS worker_online,
            CASE WHEN recent.host_metrics THEN i.temperature_c END AS temperature_c,
            CASE WHEN recent.host_metrics THEN i.power_w::double precision END AS power_w,
            CASE WHEN recent.host_metrics THEN i.utilization_pct END AS utilization_pct,
            CASE WHEN active.id IS NOT NULL THEN 'in_use'
                 WHEN NOT ({scheduling.commercial_rig_sql('i')}) THEN 'quarantined'
                 WHEN i.boot_vga AND r.boot_passthrough_validated IS DISTINCT FROM true THEN 'blocked'
                 WHEN EXISTS (SELECT FROM gpu_bookings b WHERE {same_rig_scope("b", "i")}
                     AND b.ends_at>now() AND b.starts_at<=now()+interval '10 minutes') THEN 'reserved'
                 WHEN r.available AND r.heartbeat > clock_timestamp()-interval '20 seconds' THEN 'ready'
                 WHEN r.rig IS NOT NULL THEN 'offline'
                 ELSE 'unvalidated' END AS status
            FROM gpu_inventory i LEFT JOIN browser_rigs r USING (rig,gpu)
            LEFT JOIN sessions active ON active.rig=i.rig AND active.gpu=i.gpu
                AND active.state NOT IN ('FAILED','COMPLETED')
            CROSS JOIN LATERAL (SELECT active.id IS NULL AND
                i.last_audited_at > clock_timestamp()-interval '3 minutes' AS host_metrics) recent
            ORDER BY i.rig,i.pci_bdf""").fetchall()


@app.get("/api/rigs/inventory")
def rig_inventory():
    with db() as conn:
        devices = gpu_inventory(conn)
    if not g.account["admin"]:
        fields = ("rig", "gpu", "model", "bookable", "status")
        devices = [{key: gpu[key] for key in fields} for gpu in devices if scheduling.commercial_rig_allowed(gpu["rig"])]
    return jsonify(devices)


def bookings_enabled():
    return os.environ.get("PCG_BOOKINGS") == "1"


def gpu_target(data):
    rig, gpu = data.get("rig"), data.get("gpu")
    if not isinstance(rig, str) or not re.fullmatch(r"rig[1-9][0-9]{0,5}", rig):
        abort(400, "Rig invalid.")
    if not isinstance(gpu, str) or not re.fullmatch(r"GPU-[0-9a-f-]{36}", gpu):
        abort(400, "Placă video invalidă.")
    return rig, gpu


def requested_gpu_model(data):
    if "gpu_model" not in data:
        return None
    model = data["gpu_model"]
    if not scheduling.enabled() or model not in scheduling.GPU_MODELS or "rig" in data or "gpu" in data:
        abort(400, "Alege un model de placă video valid.")
    return model


def booking_utc(value, *, whole_seconds=False):
    try:
        at = datetime.fromisoformat(value)
        if at.utcoffset() is not None and not at.microsecond and (whole_seconds or not at.second):
            return at.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    abort(400, "Alege data și ora cu fus orar valid.")


@app.get("/api/bookings")
def bookings():
    if scheduling.enabled():
        with db() as conn:
            return jsonify(conn.execute("""SELECT b.id,b.rig,b.gpu,b.starts_at,b.ends_at,i.model,b.game_app_id,
                extract(epoch FROM b.ends_at-b.starts_at)::integer AS seconds,
                s.id AS session_id, (b.game_app_id IS NULL AND b.released_at IS NULL
                  AND clock_timestamp()>=b.starts_at AND clock_timestamp()<b.ends_at) AS can_start,
                CASE WHEN b.released_at IS NOT NULL THEN 'RELEASED'
                     WHEN s.state IS NOT NULL THEN s.state
                     WHEN clock_timestamp()>=b.ends_at THEN 'EXPIRED'
                     WHEN (SELECT count(*) FROM sessions t WHERE t.booking_id=b.id AND t.state='FAILED')>=2 THEN 'FAILED'
                     WHEN clock_timestamp()>=b.starts_at AND b.game_app_id IS NOT NULL THEN 'DELAYED'
                     ELSE 'CONFIRMED' END AS state
                FROM gpu_bookings b LEFT JOIN gpu_inventory i USING (rig,gpu)
                LEFT JOIN LATERAL (SELECT id,state FROM sessions WHERE booking_id=b.id
                    AND state<>'FAILED' ORDER BY requested_at DESC LIMIT 1) s ON true
                WHERE b.account_id=%s ORDER BY b.starts_at DESC LIMIT 100""", (g.account["id"],)).fetchall())
    with db() as conn:
        return jsonify(conn.execute("""SELECT b.id,b.rig,b.gpu,b.starts_at,b.ends_at,i.model,
            extract(epoch FROM b.ends_at-b.starts_at)::integer AS seconds,
            clock_timestamp()>=b.starts_at AND clock_timestamp()<b.ends_at AS can_start
            FROM gpu_bookings b LEFT JOIN gpu_inventory i USING (rig,gpu)
            WHERE b.account_id=%s ORDER BY b.starts_at DESC LIMIT 100""", (g.account["id"],)).fetchall())


@app.get("/api/waitlist")
def waitlist_status():
    with db() as conn:
        return jsonify(waitlist.status(conn, g.account["id"]))


@app.post("/api/waitlist")
def waitlist_join():
    data = body()
    app_id = data.get("game_app_id")
    if type(app_id) is not int or app_id not in (271590, 3240220, 730):
        abort(400, "Alege un joc disponibil.")
    with db() as conn:
        if conn.execute("""SELECT 1 FROM sessions WHERE account_id=%s
            AND state NOT IN ('COMPLETED','FAILED')""", (g.account["id"],)).fetchone():
            abort(409, "Ai deja o sesiune activă.")
        entry = waitlist.enqueue(conn, g.account["id"], app_id)
        waitlist.offer_next(conn)
        current = waitlist.status(conn, g.account["id"])
    return {"ok": True, "entry": current or entry}, 202


@app.delete("/api/waitlist")
def waitlist_leave():
    with db() as conn:
        removed = waitlist.cancel(conn, g.account["id"])
    return {"ok": True, "removed": removed}


@app.get("/api/scheduling/options")
def scheduling_options():
    account = g.account["id"]
    game = request.args.get("game")
    game_id = int(game) if game and game.isdecimal() and int(game) in windows_games.CATALOG_APP_IDS else None
    exact = request.args.get("exact") == "1"
    with db() as conn:
        slots = windows_customer_stream.private_slots(conn, account, game_id) if game_id is not None else ()
    choices = []
    with db() as conn:
        starts = request.args.get("starts")
        current = booking_utc(starts) if starts is not None else scheduling.now(conn)
        available_seconds = min(14400, balance(conn, account))
        requested_seconds = request.args.get("seconds", type=int)
        all_time = request.args.get("all_time") == "1"
        if all_time and requested_seconds is not None and requested_seconds != available_seconds:
            abort(409, "Pentru durata exactă trebuie selectat întregul sold disponibil.")
        if requested_seconds is not None and requested_seconds > available_seconds:
            abort(409, "Soldul disponibil nu acoperă durata solicitată.")
        if not slots:
            return jsonify([])
        for rig, gpu in slots:
            row = conn.execute("SELECT model,pci_bdf FROM gpu_inventory WHERE rig=%s AND gpu=%s",
                               (rig, gpu)).fetchone()
            heartbeat = conn.execute("""SELECT 1 FROM windows_catalog_slots
                WHERE rig=%s AND gpu=%s AND %s = ANY(apps) AND state='idle'
                  AND policy='GAMING_AND_MINING'
                  AND last_seen>clock_timestamp()-interval '30 seconds'""",
                (rig, gpu, game_id)).fetchone()
            if (not row or not heartbeat
                    or not scheduling.session_slot_free(conn, account, rig,
                                                        scheduling.parallel_gpu(rig, gpu))):
                continue
            maximum = available_seconds
            while maximum >= 1800 and scheduling.booking_conflicts(
                    conn, account, rig, current, current + scheduling.PREP + timedelta(seconds=maximum), gpu=gpu):
                maximum -= 1800
            if maximum >= (1 if exact else 1800):
                choices.append({"rig": rig, "gpu": gpu, "model": row["model"],
                                "pci_bdf": row["pci_bdf"],
                                "gpu_model": scheduling.gpu_family(row["model"]),
                                "max_seconds": maximum,
                                "max_minutes": max(0, maximum // 1800 * 30)})
    return jsonify(choices)


@app.post("/api/bookings")
def book():
    if not bookings_enabled():
        abort(503, "Rezervările se activează după actualizarea gateway-ului de streaming.")
    data = body()
    model = requested_gpu_model(data)
    rig, gpu = (None,None) if model else gpu_target(data)
    if rig and not scheduling.commercial_rig_allowed(rig):
        abort(409, "Acest rig nu este disponibil pentru rezervări.")
    all_time = data.get("all_time") is True
    if all_time and not scheduling.enabled():
        abort(400, "Alegerea soldului exact necesită planificare.")
    starts = booking_utc(data.get("starts_at"))
    ends = booking_utc(data.get("ends_at"), whole_seconds=all_time)
    try:
        booking = UUID(data.get("request_id", ""))
    except (ValueError, TypeError, AttributeError):
        abort(400, "Identificator de cerere invalid.")
    duration = ends-starts
    if not scheduling.enabled() and not timedelta(minutes=30) <= duration <= timedelta(hours=8):
        abort(400, "Rezervă între 30 de minute și 8 ore.")
    seconds = int(duration.total_seconds())
    planned = scheduling.enabled()
    game_app_id = data.get("game_app_id") if planned else None
    flexible = planned and (model is not None or data.get("flexible") is True)
    if planned:
        try:
            scheduling.duration(seconds, all_time=all_time)
        except ValueError:
            abort(400, "Alege între 30 de minute și 4 ore, în pași de 30 de minute.")
        if type(game_app_id) is not int or game_app_id not in windows_games.CATALOG_APP_IDS:
            abort(400, "Alege un joc din bibliotecă.")
    account = g.account["id"]
    with db() as conn:
        if planned:
            scheduling.lock(conn)
        conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))
        prior = conn.execute("SELECT * FROM gpu_bookings WHERE id=%s", (booking,)).fetchone()
        if prior:
            if planned:
                valid = prior["account_id"] == account and prior["request_payload"] == data
            else:
                valid = (prior["account_id"],prior["rig"],prior["gpu"],prior["starts_at"],prior["ends_at"]) == (
                    account,rig,gpu,starts,ends)
            if not valid:
                abort(409, "Identificator reutilizat cu alte date.")
            return {"id": booking, "seconds": seconds}
        now = conn.execute("SELECT clock_timestamp() AS at").fetchone()["at"]
        if not now+timedelta(minutes=15) <= starts <= now+timedelta(days=30):
            abort(400, "Alege un început la cel puțin 15 minute și cel mult 30 de zile în viitor.")
        if planned:
            if model:
                choices = scheduling.booking_options(conn, account, game_app_id, starts, ends)
                available = next((item for item in choices if scheduling.gpu_family(item["model"]) == model), None)
                if not available:
                    abort(409, f"Nicio placă {model} nu mai este disponibilă în intervalul ales.")
                rig, gpu = available["rig"], available["gpu"]
            if not scheduling.eligible(conn, game_app_id, rig=rig, gpu=gpu):
                abort(409, "Configurația nu este online sau nu oferă jocul ales.")
            if (scheduling.booking_conflicts(conn, account, rig, starts, ends, gpu=gpu)
                    or scheduling.live_conflict(conn, account, rig, starts, ends, gpu=gpu)):
                abort(409, "Intervalul nu mai este liber. Verifică alte configurații.")
            available_balance = scheduling.booking_balance(conn, account)
            if all_time and available_balance != seconds:
                abort(409, "Soldul disponibil s-a schimbat. Alege din nou timpul rămas.")
            if available_balance < seconds:
                abort(409, "Sold insuficient pentru rezervare și sesiunea curentă.")
            try:
                conn.execute("""INSERT INTO gpu_bookings(id,account_id,rig,gpu,starts_at,ends_at,game_app_id,flexible,request_payload)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (booking,account,rig,gpu,starts,ends,game_app_id,flexible,Jsonb(data)))
            except (psycopg.errors.ExclusionViolation, psycopg.errors.UniqueViolation):
                abort(409, "Intervalul nu mai este liber. Verifică alte configurații.")
            scheduling.event(conn, booking, "CONFIRMED")
        else:
            if not conn.execute("""SELECT r.rig FROM browser_rigs r JOIN gpu_inventory i USING (rig,gpu)
                WHERE r.rig=%s AND r.gpu=%s AND (i.boot_vga IS DISTINCT FROM true OR r.boot_passthrough_validated)
                  AND (r.rig<>'rig1' OR (r.available AND r.heartbeat>clock_timestamp()-interval '20 seconds')) FOR UPDATE OF r""", (rig, gpu)).fetchone():
                abort(409, "Placa nu este validată pentru rezervări.")
            lock_rig_capacity(conn, rig)
            gpu_scope = scheduling.parallel_gpu(rig, gpu)
            if conn.execute("""SELECT 1 FROM gpu_bookings WHERE
                ((rig=%s AND (%s::text IS NULL OR gpu=%s)
                  AND starts_at < %s + interval '10 minutes'
                  AND ends_at + interval '10 minutes' > %s)
                 OR (account_id=%s AND starts_at < %s AND ends_at > %s)) LIMIT 1""",
                (rig, gpu_scope, gpu_scope, ends, starts, account, ends, starts)).fetchone():
                scope = "aceleiași plăci" if gpu_scope else "aceluiași rig"
                abort(409, f"Interval ocupat. Păstrăm 10 minute între rezervările {scope}.")
            if balance(conn, account) < seconds:
                abort(409, "Sold insuficient pentru întregul interval.")
            created = conn.execute("""INSERT INTO gpu_bookings(id,account_id,rig,gpu,starts_at,ends_at)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id""",
                (booking, account, rig, gpu, starts, ends)).fetchone()
            if not created:
                abort(409, "Identificator reutilizat cu alte date.")
        conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                        VALUES (%s,%s,'ADJUSTMENT',%s,%s)""",
                     (account, -seconds, "Rezervare GPU · " + rig, booking))
    return {"id": booking, "seconds": seconds}, 201


@app.get("/api/game-library")
def game_library():
    games = []
    with db() as conn:
        statuses = catalog_statuses(conn)
        for app_id, game in windows_games.GAMES.items():
            status = statuses.get(app_id)
            catalog_state = status["state"] if status else "INSTALLED"
            free_to_play = bool(status and status["free_to_play"])
            build = windows_customer_stream.game_build(app_id, game.build)
            if build is None:
                continue
            slots = [
                (rig, gpu) for rig, gpu in windows_customer_stream.private_slots(conn, g.account["id"], app_id)
                if conn.execute("""SELECT 1 FROM windows_catalog_slots
                    WHERE rig=%s AND gpu=%s AND %s = ANY(apps) AND state='idle'
                      AND policy='GAMING_AND_MINING'
                      AND last_seen>clock_timestamp()-interval '30 seconds'""",
                    (rig, gpu, app_id)).fetchone()
            ]
            for rig in dict.fromkeys(rig for rig, _ in slots):
                games.append({"rig": rig, "app_id": app_id, "build": build,
                              "state": catalog_state,
                              "free_to_play": free_to_play,
                              "commercial_authorized": bool(
                                  status and status["commercial_authorized"]),
                              "account_provider": {
                                  2357570: "Battle.net",
                                  230410: "Warframe",
                              }.get(app_id),
                              "gpus": [gpu for slot_rig, gpu in slots if slot_rig == rig]})
    return jsonify(games)


@app.get("/intrare")
def session_entry():
    response = app.make_response(render_template("session-entry.html"))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/session-invite")
def consume_session_invite():
    token = body().get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        abort(404, "Linkul de sesiune nu este valid.")
    with db() as conn:
        invite = conn.execute("""SELECT i.game_app_id,i.rig,i.gpu,i.duration_seconds,
                a.id AS account_id,a.email_verified_at,a.access_state
            FROM session_invites i JOIN accounts a ON a.id=i.account_id
            WHERE i.token_hash=%s AND i.consumed_at IS NULL
              AND i.expires_at>clock_timestamp() FOR UPDATE OF i,a""",
            (digest(token),)).fetchone()
        if not invite:
            abort(404, "Linkul de sesiune a expirat sau a fost folosit.")
        if not invite["email_verified_at"] or invite["access_state"] != "APPROVED":
            abort(403, "Contul CloudGaming nu este încă activ.")
        conn.execute("""UPDATE session_invites SET consumed_at=clock_timestamp()
            WHERE token_hash=%s""", (digest(token),))
        response = authenticated_response(conn, invite["account_id"], jsonify(
            game_app_id=invite["game_app_id"], rig=invite["rig"], gpu=invite["gpu"],
            duration_seconds=invite["duration_seconds"],
        ))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/game-saves")
def game_saves():
    with db() as conn:
        return jsonify(game_vault.current_saves(conn, g.account["id"]))


def qa_rust_target(rig, gpu):
    from staging_topology import QA_STREAM_TARGETS, RIG_SLOTS
    target = QA_STREAM_TARGETS.get(rig)
    if not target:
        return False
    runtime = Path(app.root_path) / "runtime"
    if not (runtime / f"qa-{rig}-rust-selkies").is_file():
        return False
    if rig != "rig4" and (runtime / f"qa-{rig}-all-media-slots").is_file():
        return any(slot.uuid == gpu for slot in RIG_SLOTS[rig].values())
    return RIG_SLOTS[rig][f"0000:{target[0]}:00.0"].uuid == gpu


def qa_direct_media(conn, rig, gpu, session):
    if rig != "rig4" and not qa_rust_target(rig, gpu):
        return None
    row = conn.execute("""SELECT i.pci_bdf FROM sessions s JOIN gpu_inventory i USING (rig,gpu)
        JOIN qa_session_entitlements q ON q.account_id=s.qa_entitlement_account
        WHERE s.id=%s AND s.rig=%s AND s.gpu=%s AND q.disabled_at IS NULL
        AND q.expires_at>clock_timestamp() AND s.start_request_payload->>'qa_transport'='webrtc'""",
        (session, rig, gpu)).fetchone()
    if not row:
        return None
    from staging_topology import RIG_SLOTS, session_media_port
    bdf = row["pci_bdf"]
    if bdf not in RIG_SLOTS[rig] or RIG_SLOTS[rig][bdf].uuid != gpu:
        abort(409, "Unverified QA media GPU")
    return {"client": qa_media_client(rig), "port": session_media_port(rig, bdf[5:7])}


def qa_media_client(rig="rig4"):
    from ipaddress import IPv4Address
    from staging_egress import QaUdpIngress
    from staging_topology import QA_STREAM_TARGETS

    try:
        client = IPv4Address((Path(app.root_path) / "runtime/qa-webrtc-client").read_text().strip())
        QaUdpIngress(client, IPv4Address("192.168.1.137"), 50000)
        if str(client) in {QA_STREAM_TARGETS.get(rig, ("", "", "86.124.100.90"))[2], "31.97.46.227"}:
            raise ValueError("Use a separate public browser client")
    except (OSError, ValueError):
        abort(503, "Public QA media client is not configured")
    return str(client)


def remote_seed(rig, session, restore, model, *, egress_slot=None, media=None, qa_profile=False, qa_playout=False, qa_trace=False, qa_native=False):
    root = Path(__file__).resolve().parent
    env = dict(os.environ)
    env.update(PCG_RIG3_STEAM_EGRESS="1", PCG_GTA_RESTORE_STDIN="1" if restore else "0")
    mode = f"--webrtc-{rig}-internet"
    if egress_slot:
        mode = "--offline"
        env["PCG_STAGING_RIG4_EGRESS_SLOT"] = egress_slot
        env["PCG_MULTI_VM_SEED_RIG"] = rig
        if qa_profile:
            env["PCG_QA_1080P_BITRATE"] = "1"
        if media:
            env["PCG_QA_DIRECT_PORT"] = str(media["port"])
            if qa_playout:
                env["PCG_QA_RECEIVER_PLAYOUT"] = "1"
            if qa_native:
                env["PCG_QA_GTA_NATIVE"] = "1"
            if qa_trace:
                env["PCG_QA_FRAME_TRACE"] = "1"
    try:
        result = subprocess.run(
            ["bash", "scripts/build-browser-seed.sh", mode,
             session, "https://localhost" if egress_slot else os.environ["APP_ORIGIN"], model],
            cwd=root, env=env, input=json.dumps(restore["files"]).encode() if restore else b"",
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12, check=True,
        )
    except (subprocess.SubprocessError, OSError):
        abort(503, "Unable to build the private guest seed")
    iso = Path(result.stdout.decode().strip())
    if not (iso.parent.parent == root / "runtime" and iso.name == "browser.iso"
            and re.fullmatch(r"browser-seed\.[A-Za-z0-9]{8}", iso.parent.name)
            and not iso.is_symlink() and 0 < iso.stat().st_size <= 100 * 1024**2):
        abort(503, "Invalid seed output")
    source = iso.open("rb")
    iso.unlink()
    response = send_file(source, mimetype="application/octet-stream", max_age=0)
    response.headers["Cache-Control"] = "no-store"
    if restore:
        response.headers["X-PCG-Save-Parent"] = str(restore["version"])
    return response


@app.post("/internal/rig-worker/<rig>")
def rig_worker(rig):
    if (rig not in ({"rig1", "rig3", "rig4"} | set(scheduling.parallel_rigs()))
            or os.environ.get("PCG_PUBLIC_GATEWAY") == "1"):
        abort(404)
    expected = os.environ.get(f"PCG_{rig.upper()}_TOKEN_SHA256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        abort(404)
    authorization = request.headers.get("Authorization", "")
    if not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", authorization) or not secrets.compare_digest(
        expected, digest(authorization[7:])
    ):
        abort(403)
    request.max_content_length = game_vault.MAX_UPLOAD + 8192
    payload = body()
    gpu, action, args = (payload.get(key) for key in ("gpu", "action", "args"))
    if (not isinstance(gpu, str) or not re.fullmatch(r"GPU-[0-9a-f-]{36}", gpu)
            or not isinstance(args, list) or len(args) > 2
            or any(not isinstance(arg, str) or len(arg) > 64 for arg in args)):
        abort(400, "Invalid worker request")
    if not isinstance(action, str) or action not in {
        "advertise", "claim", "machine", "restore-seed", "startup-failure",
        "advance", "webrtc-ready", "websocket-ready", "state", "stop", "finalize", "seed", "commit-save",
        "pearl-window", "windows-save-grant", "windows-media", "windows-pending",
        "developer-pending", "developer-media",
    }:
        abort(400, "Unknown worker operation")
    if action == "advance" and args[-1:] == ["READY"]:
        abort(400, "Remote readiness must publish its WebRTC transport")
    windows_control = os.environ.get("PCG_WINDOWS_CONTROL_ORIGIN") == "1"
    if windows_control and action not in {
        "windows-pending", "windows-media", "windows-save-grant", "advance", "state", "stop", "finalize",
        "developer-pending", "developer-media",
    }:
        abort(404)
    from scripts.browser_worker_db import perform_on_device
    egress_slot = None
    media = None
    qa_profile = False
    qa_playout = False
    qa_trace = False
    qa_native = False
    try:
        with db() as conn:
            if not conn.execute("SELECT 1 FROM gpu_inventory WHERE rig=%s AND gpu=%s",
                                (rig, gpu)).fetchone():
                abort(404)
            if windows_control and action not in {
                    "windows-pending", "windows-media", "developer-pending", "developer-media"} and (
                    not args or not conn.execute("""SELECT 1 FROM windows_customer_streams w
                        JOIN sessions s ON s.id=w.session_id
                        WHERE s.id=%s AND s.rig=%s AND s.gpu=%s""", (UUID(args[0]), rig, gpu)).fetchone()):
                abort(404)
            if action in {"websocket-ready", "webrtc-ready", "seed"} and args:
                if conn.execute("SELECT 1 FROM windows_customer_streams WHERE session_id=%s", (UUID(args[0]),)).fetchone():
                    abort(409, "Windows leases use the isolated worker")
            if action == "windows-pending":
                if args:
                    abort(400, "Invalid Windows discovery request")
                if os.environ.get("PCG_WINDOWS_CUSTOMER_STREAM") != "1":
                    abort(409, "Windows streaming is disabled")
                applications = payload.get("apps", [3240220, 730])
                if (not isinstance(applications, list) or not applications
                        or len(set(applications)) != len(applications)
                        or any(type(app_id) is not int or app_id not in windows_games.CATALOG_APP_IDS
                               for app_id in applications)):
                    abort(400, "Invalid Windows application advertisement")
                health = payload.get("health")
                if health is not None and (
                        not isinstance(health, dict)
                        or type(health.get("ok")) is not bool
                        or not isinstance(health.get("code"), str)
                        or not re.fullmatch(
                            r"WINDOWS_LICENSE_(?:READY|EVALUATION|INACTIVE|AMBIGUOUS|PROBE_UNAVAILABLE)",
                            health["code"])):
                    abort(400, "Invalid Windows health report")
                if health is not None:
                    health.setdefault("licensed", health["code"] == "WINDOWS_LICENSE_READY")
                    health.setdefault("activation_required",
                                      health["code"] == "WINDOWS_LICENSE_INACTIVE")
                    if (type(health["licensed"]) is not bool
                            or type(health["activation_required"]) is not bool):
                        abort(400, "Invalid Windows license report")
                catalog_fault = health is not None and not health["ok"]
                result = windows_customer_stream.pending(conn, rig, gpu)
                if result and not catalog_fault:
                    result["sender_turn"] = windows_turn.sender_url(result["id"])
                conn.execute("""INSERT INTO windows_catalog_slots(
                      rig,gpu,state,apps,detail,windows_licensed,license_code,
                      license_edition,license_status,license_grace_minutes,
                      license_checked_at,last_seen)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp(),clock_timestamp())
                    ON CONFLICT (rig,gpu) DO UPDATE SET state=excluded.state,
                      apps=excluded.apps,detail=excluded.detail,
                      windows_licensed=excluded.windows_licensed,
                      license_code=excluded.license_code,
                      license_edition=excluded.license_edition,
                      license_status=excluded.license_status,
                      license_grace_minutes=excluded.license_grace_minutes,
                      license_checked_at=excluded.license_checked_at,
                      last_seen=excluded.last_seen""",
                    (rig, gpu, "fault" if catalog_fault else "busy" if result else "idle",
                     applications, health["code"] if catalog_fault else None,
                     None if health is None else health["licensed"],
                     None if health is None else health["code"],
                     None if health is None else health.get("edition"),
                     None if health is None else health.get("status"),
                     None if health is None else health.get("grace_minutes")))
                conn.execute("""INSERT INTO browser_rigs(rig,gpu,available,heartbeat,windows_catalog)
                    VALUES (%s,%s,%s,clock_timestamp(),true)
                    ON CONFLICT (rig,gpu) DO UPDATE SET
                      available=excluded.available,heartbeat=excluded.heartbeat,
                      windows_catalog=true""",
                    (rig, gpu, result is None and not catalog_fault))
                response = jsonify(None if catalog_fault else result)
                response.headers["Cache-Control"] = "no-store"
                return response
            elif action == "windows-media":
                media_request = payload.get("windows")
                if len(args) != 1 or not isinstance(media_request, dict):
                    abort(400, "Invalid Windows signaling request")
                if os.environ.get("PCG_WINDOWS_CUSTOMER_STREAM") != "1" and media_request.get("operation") != "revoke":
                    abort(409, "Windows streaming is disabled")
                result = windows_customer_stream.worker(conn, rig, gpu, args[0], media_request)
                if result is None:
                    abort(409, "Windows lease is inactive or changed")
                response = jsonify(result)
                response.headers["Cache-Control"] = "no-store"
                return response
            elif action == "developer-pending":
                if args:
                    abort(400, "Invalid developer discovery request")
                result = windows_developer.pending(conn, rig=rig, gpu=gpu)
                developer_slot_heartbeat(conn, rig, gpu, busy=result is not None)
                response = jsonify(result)
                response.headers["Cache-Control"] = "no-store"
                return response
            elif action == "developer-media":
                developer_request = payload.get("developer")
                if len(args) != 1 or not isinstance(developer_request, dict):
                    abort(400, "Invalid developer media request")
                result = windows_developer.worker(
                    conn, rig=rig, gpu=gpu, lease=args[0], payload=developer_request)
                developer_slot_heartbeat(conn, rig, gpu, busy=True)
                if result is None:
                    abort(409, "Developer machine lease is inactive or changed")
                response = jsonify(result)
                response.headers["Cache-Control"] = "no-store"
                return response
            elif action == "pearl-window":
                if args or not scheduling.enabled() or rig not in scheduling.parallel_rigs():
                    abort(409, "Pearl policy is unavailable")
                result = scheduling.pearl_restart_allowed(conn, rig, gpu)
            elif action == "windows-save-grant":
                if len(args) != 1:
                    abort(400, "Invalid worker request")
                session_id = UUID(args[0])
                owner = conn.execute("""SELECT id FROM sessions WHERE id=%s
                    AND rig=%s AND gpu=%s AND game_app_id=%s
                    AND state IN ('ALLOCATING','BOOTING_VM','PREPARING_STREAM','STOPPING','CLEANING')
                    FOR UPDATE""", (session_id, rig, gpu, game_vault.APP_ID)).fetchone()
                if owner is None:
                    abort(409, "Save grant requires an owned Enhanced session")
                grant = secrets.token_urlsafe(32)
                conn.execute("DELETE FROM game_save_grants WHERE session_id=%s", (session_id,))
                conn.execute("""INSERT INTO game_save_grants (token_hash, session_id, expires_at)
                    VALUES (%s,%s,clock_timestamp()+interval '10 minutes')""", (digest(grant), session_id))
                response = jsonify({"grant": grant})
                response.headers["Cache-Control"] = "no-store"
                return response
            elif action == "seed":
                parallel_seed = args[1:] in (["multi-vm"], ["multi-vm-webrtc"]) and rig in scheduling.parallel_rigs()
                if ((len(args) != 1 and not parallel_seed)
                        or perform_on_device(conn, rig, gpu, "state", args[:1]) != "ALLOCATING"):
                    abort(409, "Guest seed requested outside allocation")
                machine = perform_on_device(conn, rig, gpu, "machine", args[:1])
                if machine.get("game_app_id") not in game_vault.PILOT_BUILDS:
                    abort(409, "Missing game assignment")
                device = conn.execute("SELECT model,pci_bdf FROM gpu_inventory WHERE rig=%s AND gpu=%s", (rig, gpu)).fetchone()
                if not device:
                    abort(409, "Inventarul GPU lipsește.")
                if parallel_seed:
                    from staging_topology import RIG_SLOTS
                    bdf = device["pci_bdf"]
                    if bdf not in RIG_SLOTS[rig] or RIG_SLOTS[rig][bdf].uuid != gpu:
                        abort(409, "Unverified multi-VM GPU identity")
                    egress_slot = bdf[5:7]
                    media = qa_direct_media(conn, rig, gpu, UUID(args[0]))
                    qa_profile = rig == "rig4" and conn.execute("""SELECT 1 FROM sessions
                        WHERE id=%s AND qa_entitlement_account IS NOT NULL
                        AND start_request_payload->>'qa_transport' IN ('websocket','webrtc')""",
                        (UUID(args[0]),)).fetchone() is not None
                    qa_playout = bool(media) and conn.execute("""SELECT 1 FROM sessions
                        WHERE id=%s AND start_request_payload->>'qa_playout'='receiver'""",
                        (UUID(args[0]),)).fetchone() is not None
                    qa_trace = bool(media) and conn.execute("""SELECT 1 FROM sessions
                        WHERE id=%s AND start_request_payload->'qa_trace'='true'::jsonb""",
                        (UUID(args[0]),)).fetchone() is not None
                    qa_native = bool(media) and rig == "rig2" and media["port"] == 51000 and (
                        Path(app.root_path) / "runtime/qa-owner-gta-native"
                    ).is_file() and conn.execute("""SELECT 1 FROM sessions s JOIN accounts a ON a.id=s.account_id
                        WHERE s.id=%s AND s.qa_entitlement_account=a.id AND s.game_app_id IN (271590,3240220)
                        AND a.admin AND lower(a.email)=%s""",
                        (UUID(args[0]), "paul.somesan02@gmail.com")).fetchone() is not None
                    if bool(media) != (args[1] == "multi-vm-webrtc"):
                        abort(409, "Inconsistent QA media assignment")
                restore = (perform_on_device(conn, rig, gpu, "restore-seed", args[:1])
                           if machine["game_app_id"] == game_vault.APP_ID else None)
            elif action == "commit-save":
                snapshot = payload.get("snapshot")
                if not isinstance(snapshot, dict):
                    abort(400, "Missing save snapshot")
                result = perform_on_device(conn, rig, gpu, action, args, snapshot=snapshot)
            else:
                result = perform_on_device(conn, rig, gpu, action, args)
                if action == "machine":
                    media = qa_direct_media(conn, rig, gpu, UUID(args[0]))
                    if media:
                        result["qa_direct_media"] = media
                    native_matrix = rig == "rig2" and not media and qa_rust_target(rig, gpu) and (
                        Path(app.root_path) / "runtime/qa-rig2-native-matrix"
                    ).is_file()
                    if media or native_matrix:
                        experiment = conn.execute("""SELECT start_request_payload->>'qa_hardware' AS hardware,
                            start_request_payload->>'qa_network' AS network,
                            start_request_payload->>'qa_architecture'='B' AS gaming_placement
                            FROM sessions WHERE id=%s AND qa_entitlement_account IS NOT NULL""",
                            (UUID(args[0]),)).fetchone()
                        if experiment and (experiment["hardware"] or experiment["network"] or experiment["gaming_placement"]):
                            result["qa_experiment"] = {"hardware": experiment["hardware"] or "8x16",
                                                       "network": experiment["network"],
                                                       "local_native": native_matrix,
                                                       "gaming_placement": experiment["gaming_placement"] is True}
    except LookupError:
        abort(404)
    except ValueError:
        abort(400, "Worker operation rejected")
    if action == "seed":
        if egress_slot:
            return remote_seed(rig, args[0], restore, device["model"], egress_slot=egress_slot, media=media, qa_profile=qa_profile, qa_playout=qa_playout, qa_trace=qa_trace, qa_native=qa_native)
        return remote_seed(rig, args[0], restore, device["model"])
    return jsonify(result)


@app.route("/internal/game-save", methods=["GET", "POST"])
def internal_game_save():
    token = request.headers.get("Authorization", "").removeprefix("Bearer ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        abort(401)
    request.max_content_length = game_vault.MAX_UPLOAD + 8192
    with db() as conn:
        # Acquire locks in the same owner-then-session order as admission.
        token_hash = digest(token)
        if request.method == "POST" and not conn.execute("""SELECT a.id FROM game_save_grants g
            JOIN sessions s ON s.id=g.session_id JOIN accounts a ON a.id=s.account_id
            WHERE g.token_hash=%s AND g.expires_at>clock_timestamp() FOR UPDATE OF a""",
            (token_hash,)).fetchone():
            abort(403)
        session = conn.execute("""SELECT s.id,s.account_id,s.rig,s.state FROM game_save_grants g
            JOIN sessions s ON s.id=g.session_id WHERE g.token_hash=%s AND g.expires_at>clock_timestamp()
               AND s.game_app_id=%s AND s.state NOT IN ('COMPLETED','FAILED')
            FOR UPDATE OF s""",
            (token_hash, game_vault.APP_ID)).fetchone()
        if not session:
            abort(403)
        if request.method == "GET":
            head = game_vault.latest(conn, session["account_id"])
            response = jsonify({"id": head["id"] if head else None, "files":
                game_vault.load(conn, session["account_id"], head["id"]) if head else {}})
            response.headers["Cache-Control"] = "no-store"
            return response
        if session["state"] not in ("STOPPING", "CLEANING"):
            abort(409, "Snapshot allowed during cleanup only.")
        data = body()
        try:
            parent = UUID(data["parent"]) if data.get("parent") else None
            return game_vault.commit(conn, session["account_id"], data.get("files"),
                                     rig=session["rig"], build=data.get("build"), parent=parent,
                                     session=session["id"]), 201
        except (TypeError, ValueError, AttributeError) as exc:
            abort(400, str(exc))


@app.get("/api/wallet")
def wallet():
    with db() as conn:
        return jsonify(conn.execute("""SELECT id,delta,kind,reason,created_at FROM ledger
            WHERE account_id=%s ORDER BY id DESC LIMIT 200""", (g.account["id"],)).fetchall())


@app.get("/api/sessions")
def sessions():
    with db() as conn:
        return jsonify(conn.execute("""SELECT s.id,s.state,s.game_app_id,s.requested_at,s.ready_at,
            s.ended_at,s.billed,s.disconnect_deadline,s.compute_profile,
            c.id AS compensation_claim_id,c.refund_seconds,c.bonus_seconds,
            c.status AS compensation_status
            FROM sessions s
            LEFT JOIN LATERAL (
                SELECT id,refund_seconds,bonus_seconds,status
                FROM compensation_claims WHERE session_id=s.id
                ORDER BY created_at DESC LIMIT 1
            ) c ON true
            WHERE s.account_id=%s ORDER BY s.requested_at DESC LIMIT 100""",
            (g.account["id"],)).fetchall())


@app.get("/api/compensations")
def compensations():
    with db() as conn:
        return jsonify(conn.execute("""SELECT c.id,c.session_id,c.booking_id,c.refund_seconds,
            c.bonus_seconds,c.status,c.reason,c.created_at,i.id AS incident_id,
            i.opened_at,i.resolved_at
            FROM compensation_claims c JOIN incidents i ON i.id=c.incident_id
            WHERE c.account_id=%s ORDER BY c.created_at DESC LIMIT 100""",
            (g.account["id"],)).fetchall())


@app.post("/api/sessions")
def start():
    data = body()
    profile = data.get("compute_profile", "standard")
    model = requested_gpu_model(data)
    rig, gpu = gpu_target(data) if "rig" in data or "gpu" in data else (None, None)
    game_app_id = data.get("game_app_id")
    if game_app_id is not None or data.get("steam_import") is True:
        with db() as slots_conn:
            slots = windows_customer_stream.private_slots(slots_conn, g.account["id"], game_app_id)
        if (type(game_app_id) is not int or not slots
                or data.get("qa") is True or data.get("steam_import") is True):
            abort(403, "Jocul nu este disponibil momentan pentru configurația selectată.")
        try:
            return start_private_windows(data, slots, rig, gpu, model)
        except (psycopg.errors.ExclusionViolation, psycopg.errors.UniqueViolation):
            app.logger.exception("Windows session insertion rejected")
            abort(409, "Configurația Windows este ocupată.")
    if data.get("qa") is True or data.get("qa_transport") is not None or model or data.get("all_time") is True:
        abort(400, "Alege o configurație disponibilă.")
    if not isinstance(profile, str) or profile not in COMPUTE_PROFILES:
        abort(400, "Profil de performanță necunoscut.")
    if rig and not scheduling.commercial_rig_allowed(rig):
        abort(409, "Acest rig nu este disponibil.")
    booking = None
    if data.get("booking_id") is not None:
        if not bookings_enabled():
            abort(503, "Rezervările se activează după actualizarea gateway-ului de streaming.")
        try:
            booking = UUID(data["booking_id"])
        except (ValueError, TypeError, AttributeError):
            abort(400, "Rezervare invalidă.")
    with db() as conn:
        if scheduling.enabled():
            scheduling.lock(conn)
        account = g.account["id"]
        conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))
        if booking:
            slot = conn.execute("""SELECT rig,gpu FROM gpu_bookings
                WHERE id=%s AND account_id=%s AND game_app_id IS NULL AND released_at IS NULL
                  AND starts_at<=clock_timestamp() AND ends_at>clock_timestamp()""",
                (booking, account)).fetchone()
            if not slot:
                abort(409, "Poți porni rezervarea numai în intervalul confirmat.")
            rig, gpu = slot["rig"], slot["gpu"]
        elif balance(conn, account) <= 0:
            abort(409, "Sold insuficient")
        if conn.execute("""SELECT 1 FROM sessions WHERE account_id=%s
            AND state NOT IN ('COMPLETED','FAILED')""", (account,)).fetchone():
            abort(409, "Există deja o sesiune activă")
        try:
            secure_origin(os.environ.get("STREAM_ORIGIN", ""))
            secure_origin(os.environ["APP_ORIGIN"])
        except ValueError:
            abort(503, "Originea HTTPS de streaming nu este configurată.")
        session = uuid4()
        if not reserve(conn, session, account, performance=profile == "performance",
                       rig=rig, gpu=gpu, booking=booking):
            abort(503, "Niciun worker cu GPU eligibil nu este disponibil.")
        conn.execute("UPDATE sessions SET compute_profile=%s WHERE id=%s", (profile, session))
    return {"id": str(session), "state": "REQUESTED"}, 202


@app.get("/api/windows-ipv4/prove")
def windows_ipv4_witness():
    if (os.environ.get("APP_ORIGIN") != windows_ipv4_proof.ORIGIN
            or request.headers.get("Origin") != windows_ipv4_proof.ORIGIN
            or request.remote_addr not in ("127.0.0.1", "::1")):
        abort(404)
    proof = windows_ipv4_proof.prove(request.args.get("challenge"),
                                     request.headers.get("X-PCG-Gateway-Peer"))
    response = jsonify(proof=proof) if proof else jsonify(error="Adresa IPv4 nu a putut fi confirmată.")
    response.headers["Access-Control-Allow-Origin"] = windows_ipv4_proof.ORIGIN
    response.headers["Cache-Control"] = "no-store"
    return response, 200 if proof else 409


def start_private_windows(data, slots, requested_rig, requested_gpu, model):
    app_id = data["game_app_id"]
    mode = data.get("windows_mode", "play")
    if mode not in ("play", "setup"):
        abort(400, "Mod Windows necunoscut.")
    if mode == "setup":
        with db() as setup_conn:
            if app_id != game_vault.APP_ID or not windows_customer_stream.persistent_account(
                    setup_conn, g.account["id"]):
                abort(403, "Configurarea Steam nu este disponibilă pentru această sesiune.")
    if (data.get("compute_profile", "standard") != "standard" or data.get("booking_id") is not None
            or data.get("qa_transport") is not None):
        abort(400, "Alege o configurație disponibilă pentru sesiune.")
    if requested_rig and (requested_rig, requested_gpu) not in slots:
        abort(409, "Configurația solicitată nu mai este disponibilă.")
    try:
        all_time = data.get("all_time") is True
        seconds = scheduling.duration(data.get("duration_seconds"), all_time=all_time)
        start_key = UUID(data.get("request_id", ""))
    except (ValueError, AttributeError, TypeError):
        abort(400, "Alege durata sesiunii și încearcă din nou.")
    peer = windows_customer_stream.public_peer(request.headers.get("X-PCG-Gateway-Peer")) if (
        request.remote_addr in ("127.0.0.1", "::1")) else None
    login = request.cookies.get(login_cookie(), "")
    proof = data.pop("windows_ipv4_proof", None)
    if not peer and proof is not None:
        peer = windows_ipv4_proof.verify(proof, login, start_key)
    if not peer:
        ticket = windows_ipv4_proof.challenge(login, start_key) if (
            proof is None and os.environ.get("APP_ORIGIN") == windows_ipv4_proof.ORIGIN) else None
        response = jsonify(error="Nu am putut confirma adresa IPv4 pentru conexiunea UDP directă la joc.",
                           ipv4_challenge=ticket)
        response.headers["Cache-Control"] = "no-store"
        return response, 409
    account = g.account["id"]
    with db() as conn:
        scheduling.lock(conn)
        conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))
        prior = conn.execute("""SELECT s.id,s.state,s.start_request_payload
            FROM sessions s JOIN windows_customer_streams w ON w.session_id=s.id
            WHERE s.account_id=%s AND s.start_request_id=%s""", (account, start_key)).fetchone()
        if prior:
            if prior["start_request_payload"] != data:
                abort(409, "Solicitarea a fost folosită cu alte opțiuni.")
            return {"id": str(prior["id"]), "state": prior["state"]}, 200
        if mode == "play" and balance(conn, account) < seconds:
            abort(409, "Sold insuficient pentru durata aleasă.")
        if mode == "play" and all_time and seconds != balance(conn, account):
            abort(409, "Pentru durata exactă trebuie selectat întregul sold disponibil.")
        current = scheduling.now(conn)
        until = current + scheduling.PREP + timedelta(seconds=seconds)
        offer = waitlist.claimable(conn, account, app_id)
        candidates = [(candidate_rig, gpu) for candidate_rig, gpu in slots
                      if (requested_rig is None or candidate_rig == requested_rig)
                      and (requested_gpu is None or gpu == requested_gpu)]
        if offer:
            if requested_rig is not None and (requested_rig, requested_gpu) != (offer["rig"], offer["gpu"]):
                abort(409, "Folosește sistemul rezervat prin oferta din lista de așteptare.")
            candidates = [(rig, gpu) for rig, gpu in candidates
                          if (rig, gpu) == (offer["rig"], offer["gpu"])]
        if mode == "setup":
            candidates = candidates[:1]
        eligible = []
        blocked_boot_gpu = False
        for candidate_rig, candidate in candidates:
            inventory = conn.execute("""SELECT i.model,i.boot_vga,r.boot_passthrough_validated
                FROM gpu_inventory i LEFT JOIN browser_rigs r USING (rig,gpu)
                WHERE i.rig=%s AND i.gpu=%s""", (candidate_rig, candidate)).fetchone()
            boot_blocked = bool(inventory and inventory["boot_vga"]
                                and not inventory["boot_passthrough_validated"])
            blocked_boot_gpu = blocked_boot_gpu or boot_blocked
            if (inventory and not boot_blocked
                    and (not model or scheduling.gpu_family(inventory["model"]) == model)
                    and conn.execute("""SELECT 1 FROM windows_catalog_slots
                        WHERE rig=%s AND gpu=%s AND %s = ANY(apps) AND state='idle'
                          AND policy='GAMING_AND_MINING'
                          AND last_seen>clock_timestamp()-interval '30 seconds'""",
                        (candidate_rig, candidate, app_id)).fetchone()
                    and not conn.execute("""SELECT 1 FROM alert_maintenance_window m
                        WHERE m.starts_at<=clock_timestamp() AND m.ends_at>clock_timestamp()
                          AND m.scope IN ('global',%s,%s) LIMIT 1""",
                        (f"rig:{candidate_rig}", f"slot:{candidate_rig}:{candidate}")).fetchone()
                    and scheduling.session_slot_free(conn, account, candidate_rig,
                                                     scheduling.parallel_gpu(candidate_rig, candidate))
                    and not scheduling.booking_conflicts(conn, account, candidate_rig, current, until,
                                                        gpu=candidate)):
                eligible.append((candidate_rig, candidate))
        if not eligible:
            if blocked_boot_gpu:
                abort(503, "Placa video necesită validare înainte de a fi disponibilă.")
            abort(409, "Configurația Windows este ocupată sau indisponibilă.")
        rig, gpu = secrets.choice(eligible)
        lock_rig_capacity(conn, rig)
        session = uuid4()
        conn.execute("""INSERT INTO sessions(id,account_id,rig,gpu,game_app_id,state,protected_until,
            planned_seconds,start_request_id,start_request_payload)
            VALUES (%s,%s,%s,%s,%s,'REQUESTED',%s,%s,%s,%s)""",
            (session, account, rig, gpu, app_id, until, seconds, start_key, Jsonb(data)))
        conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))
        conn.execute("INSERT INTO windows_customer_streams(session_id,candidate_ipv4) VALUES (%s,%s)",
                     (session, peer))
        conn.execute("INSERT INTO events(session_id,state) VALUES (%s,'REQUESTED')", (session,))
        if offer:
            waitlist.mark_started(conn, offer["id"])
    return {"id": str(session), "state": "REQUESTED"}, 202


@app.get("/qa/stream")
def qa_stream_selector():
    with db() as conn:
        active = conn.execute("""SELECT 1 FROM qa_session_entitlements
            WHERE account_id=%s AND disabled_at IS NULL AND remaining_starts>0
            AND expires_at>=clock_timestamp()+interval '35 minutes'""", (g.account["id"],)).fetchone()
    if not active:
        abort(404)
    from staging_topology import QA_STREAM_TARGETS, RIG_SLOTS
    choices = {}
    if g.account["admin"]:
        labels = {"rig1": ("Rig 1", "RTX 4080"), "rig2": ("Rig 2", "RTX 4090"),
                  "rig3": ("Rig 3", "RTX 5080")}
        for name, (label, model) in labels.items():
            slot = QA_STREAM_TARGETS[name][0]
            gpu = RIG_SLOTS[name][f"0000:{slot}:00.0"].uuid
            if qa_rust_target(name, gpu):
                choices[name] = {"label": label, "model": model, "gpu": gpu}
    rig = request.args.get("rig") or ("rig2" if "rig2" in choices else next(iter(choices), "rig4"))
    if rig == "rig4" and not choices and not request.args.get("rig") and scheduling.commercial_rig_allowed(rig):
        choices["rig4"] = {"label": "Rig 4", "model": "RTX 5080",
                           "gpu": RIG_SLOTS["rig4"]["0000:41:00.0"].uuid}
    if rig not in choices:
        abort(404)
    qa_media_client(rig)
    response = app.make_response(render_template("qa-stream.html", gpu=choices[rig]["gpu"],
                                                 rig=rig, choices=choices, qa_architecture=(rig == "rig2" and (Path(app.root_path) / "runtime/qa-rig2-gaming-architecture").is_file()), owner_large=(rig == "rig2"
                                                     and g.account["admin"] and (g.account["email"] or "").lower() == "paul.somesan02@gmail.com"
                                                     and (Path(app.root_path) / "runtime/qa-owner-rig2-large").is_file())))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/gaming/session/<uuid:session_id>")
def gaming(session_id):
    with db() as conn:
        owned = conn.execute("""SELECT coalesce(i.model,'RTX 4090') AS model, b.transport, s.rig, s.game_app_id,
              s.start_request_payload->>'windows_mode' = 'setup' AS windows_setup,
              s.qa_entitlement_account IS NOT NULL AS qa_session,
              (s.rig IN ('rig1','rig2','rig3','rig4') AND s.qa_entitlement_account=s.account_id
                AND s.start_request_payload->>'qa_transport'='webrtc') AS qa_stream_tuning
            FROM sessions s LEFT JOIN gpu_inventory i USING (rig,gpu)
            LEFT JOIN browser_streams b ON b.session_id=s.id
            WHERE s.id=%s AND s.account_id=%s""", (session_id, g.account["id"])).fetchone()
        windows_stream = owned and conn.execute("SELECT 1 FROM windows_customer_streams WHERE session_id=%s",
                                                 (session_id,)).fetchone() is not None
    if not owned:
        abort(404)
    if windows_stream and os.environ.get("PCG_WINDOWS_CUSTOMER_STREAM") != "1":
        abort(409, "Fluxul Windows este indisponibil.")
    pilot = configured_pilot(os.environ.get("STREAM_SOCKETS")) == session_id
    allowed_public = public_pilot_enabled(os.environ.get("APP_ORIGIN"),
                                          os.environ.get("PCG_PUBLIC_WEBRTC_PILOT"), session_id)
    private_origin = os.environ.get("PCG_PRIVATE_GUEST_ORIGIN") if pilot and not allowed_public else None
    response = app.make_response(render_template("gaming.html", session_id=session_id, scheduling_enabled=scheduling.enabled(),
        enhanced=owned["game_app_id"] in windows_games.CATALOG_APP_IDS,
        game_title=(windows_games.GAMES[owned["game_app_id"]].title
                    if owned["game_app_id"] in windows_games.GAMES else "Joc Steam"),
        windows_stream=windows_stream,
        windows_setup=bool(owned["windows_setup"]),
        customer_player=owned["game_app_id"] in windows_games.CATALOG_APP_IDS and not owned["qa_session"]
            and (windows_stream or not g.account["admin"]),
        packages=available_packages(), model=owned["model"], qa_stream_tuning=owned["qa_stream_tuning"],
        qa_fullscreen=bool(owned["qa_stream_tuning"] and request.args.get("fullscreen_qa") == "1"),
        qa_compare=(request.args["qa_compare"] if owned["qa_stream_tuning"] and owned["rig"] == "rig2"
                    and request.args.get("fullscreen_qa") == "1"
                    and request.args.get("qa_compare") in ("A", "D", "E75", "E100", "E150") else ""),
        qa_default_bitrate=15000 if owned["rig"] in ("rig1", "rig2", "rig3") else 22000, webrtc_pilot=pilot or owned["transport"] == "webrtc",
        pilot_private_url=f"{private_origin}/gaming/session/{session_id}" if private_origin else None))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/sessions/<uuid:session_id>/windows-signal", methods=["GET", "POST"])
def windows_signal(session_id):
    if os.environ.get("PCG_WINDOWS_CUSTOMER_STREAM") != "1":
        abort(404)
    request.max_content_length = 72 * 1024
    submit = body() if request.method == "POST" else None
    diagnostic = submit.get("operation") == "ice-diagnostic" if isinstance(submit, dict) else False
    try:
        with db() as conn:
            result = windows_customer_stream.browser(conn, session_id, g.account["id"],
                None if diagnostic else submit,
                login_hash=digest(request.cookies.get(login_cookie(), "")))
    except LookupError:
        abort(404)
    except ValueError:
        abort(400, "Semnalizare media invalidă.")
    if result is None:
        abort(409, "Sesiunea Windows nu mai este disponibilă.")
    if diagnostic:
        names = ("udp", "srflx", "matching_ipv4", "matching_high_port", "stun_errors")
        counts = [submit.get(name) for name in names]
        if (submit.get("generation") != result["generation"]
                or any(type(count) is not int or not 0 <= count <= 128 for count in counts)):
            abort(400)
        app.logger.warning("Windows direct ICE session=%s udp=%d srflx=%d matching_ipv4=%d matching_high_port=%d stun_errors=%d",
                           session_id, *counts)
    if request.method == "POST":
        return "", 204
    relay_requested = request.args.get("transport") == "relay"
    result["ice_servers"] = windows_turn.ice_servers(
        session_id, lan=result["lan"], turn=relay_requested
    )
    if relay_requested:
        result["ice_transport_policy"] = "relay"
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response


def stream_benchmark(row, session_id):
    if row["state"] != "READY" or row["transport"] != "webrtc" or row["game_app_id"] is None:
        return None
    try:
        plan = json.loads((Path(__file__).resolve().parent / "runtime/stream-benchmark.json").read_text())
        if plan["username"] != g.account["username"] or datetime.now(timezone.utc) >= datetime.fromisoformat(plan["expires"]):
            return None
        if "session_id" in plan and plan["session_id"] != str(session_id):
            return None
    except (OSError, KeyError, ValueError, TypeError):
        return None
    elapsed = (datetime.now(timezone.utc) - row["ready_at"]).total_seconds()
    target = plan.get("target")
    if target in (12000, 15000, 18000, 22000):
        profile = {"phase": "manual", "bitrate": target}
        if "session_id" in plan and plan.get("video_buffer") in ("adaptive", "low"):
            profile["video_buffer"] = plan["video_buffer"]
        return profile
    if elapsed < 120:
        return {"phase": "warmup", "bitrate": 15000}
    if elapsed < 240:
        return {"phase": "baseline", "bitrate": 15000}
    if elapsed < 360:
        return {"phase": "quality", "bitrate": 22000}
    return {"phase": "baseline-return", "bitrate": 15000}


@app.post("/api/sessions/<uuid:session_id>/stream-sample")
def stream_sample(session_id):
    with db() as conn:
        row = conn.execute("""SELECT s.state,s.ready_at,s.game_app_id,b.transport
            FROM sessions s JOIN browser_streams b ON b.session_id=s.id
            WHERE s.id=%s AND s.account_id=%s""", (session_id, g.account["id"])).fetchone()
    plan = stream_benchmark(row, session_id) if row else None
    if not plan:
        abort(404)
    sample = body()
    fields = ("bitrateKbps", "decodedFps", "averageBufferMs", "averageFrameDecodeMs",
              "intervalLossPercent", "droppedSincePrevious", "jitterMs", "rttMs",
              "renderedFps", "presentationGapP95Ms", "freezesSincePrevious", "requestedBufferMs",
              "freezeDurationMs", "sampleDurationMs", "encodedFps", "encodingMs",
              "frameIntervalStddevMs", "frameWidth", "frameHeight")
    values = {key: sample[key] for key in fields if type(sample.get(key)) in (int, float)
              and 0 <= sample[key] <= 1000000}
    if values:
        if type(sample.get("directUdp")) is bool:
            values["directUdp"] = sample["directUdp"]
        if "requestedBufferMs" in sample and sample["requestedBufferMs"] is None:
            values["requestedBufferMs"] = None
        directory = Path(__file__).resolve().parent / "runtime/stream-benchmarks"
        directory.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(directory / f"{session_id}.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            if os.fstat(fd).st_size < 1024 * 1024:
                log = {"at": datetime.now(timezone.utc).isoformat(), **plan, **values}
                os.write(fd, (json.dumps(log) + "\n").encode())
        finally:
            os.close(fd)
    return "", 204


def compact_telemetry(value, *, depth=0):
    if depth > 4:
        return None
    if value is None or type(value) is bool:
        return value
    if type(value) in (int, float):
        return value if math.isfinite(value) and abs(value) <= 10**12 else None
    if isinstance(value, str):
        value = value[:80]
        return "[redacted]" if re.search(
            r"(?:\d{1,3}\.){3}\d{1,3}|[0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,}", value, re.I
        ) else value
    if isinstance(value, list):
        return [item for raw in value[:32] if (item := compact_telemetry(raw, depth=depth + 1)) is not None]
    if isinstance(value, dict):
        result = {}
        for key, raw in list(value.items())[:64]:
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}", key):
                continue
            item = compact_telemetry(raw, depth=depth + 1)
            if item is not None:
                result[key] = item
        return result
    return None


@app.post("/api/sessions/<uuid:session_id>/stream-telemetry")
def stream_telemetry(session_id):
    request.max_content_length = 24 * 1024
    metrics = compact_telemetry(body())
    encoded = json.dumps(metrics, separators=(",", ":")).encode()
    if not metrics or len(encoded) > 16 * 1024:
        abort(400, "Telemetrie media invalidă.")
    with db() as conn:
        row = conn.execute("""SELECT state FROM sessions
            WHERE id=%s AND account_id=%s""", (session_id, g.account["id"])).fetchone()
        if not row:
            abort(404)
        if row["state"] not in ("PREPARING_STREAM", "READY", "DISCONNECTED"):
            return "", 204
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (str(session_id),))
        recent = conn.execute("""SELECT 1 FROM session_stream_telemetry
            WHERE session_id=%s AND sampled_at>clock_timestamp()-interval '2 seconds'
            LIMIT 1""", (session_id,)).fetchone()
        if not recent:
            conn.execute("""INSERT INTO session_stream_telemetry(session_id,metrics)
                VALUES (%s,%s)""", (session_id, Jsonb(metrics)))
    return "", 204


@app.get("/api/sessions/<uuid:session_id>")
def session_status(session_id):
    with db() as conn:
        account = g.account["id"]
        row = conn.execute("""SELECT s.state,s.requested_at,s.ready_at,s.game_app_id,b.transport,s.disconnect_deadline,s.compute_profile,s.booking_id,
          CASE WHEN s.ready_at IS NOT NULL AND s.state IN ('READY','DISCONNECTED') THEN
            greatest(0, floor(extract(epoch FROM d.paid_until-clock_timestamp())))::bigint
          ELSE NULL END AS remaining
          FROM sessions s JOIN session_access_deadline d ON d.id=s.id
          LEFT JOIN browser_streams b ON b.session_id=s.id
          WHERE s.id=%s AND s.account_id=%s""", (session_id, account)).fetchone()
        if row:
            if scheduling.enabled():
                plan = conn.execute("""SELECT d.*,clock_timestamp() AS server_time, s.charge_until,
                    least(d.paid_until,s.disconnect_deadline) AS access_until
                    FROM session_access_deadline d JOIN sessions s USING(id) WHERE d.id=%s""", (session_id,)).fetchone()
                row.update(plan)
                remaining_wallet = balance(conn,account)
                if not row["booking_id"] and row["ready_at"] and row["state"] not in {"COMPLETED","FAILED"}:
                    cutoff = min(value for value in
                                 (plan["server_time"],plan["paid_until"],plan["charge_until"]) if value is not None)
                    remaining_wallet -= max(0,int((cutoff-row["ready_at"]).total_seconds()))
                row["wallet_seconds"] = max(0,remaining_wallet)
                row["booking_not_started"] = bool(plan["access_from"] and plan["access_from"] > plan["server_time"])
                if row["booking_not_started"]:
                    row["remaining"] = None
                elif plan["access_until"] and row["ready_at"]:
                    row["remaining"] = max(0,int((plan["access_until"]-plan["server_time"]).total_seconds()))
                row["deadline_reason"] = (
                    "reconnect" if plan["access_until"] != plan["paid_until"]
                    else "reservation" if row["booking_id"] is None and plan["paid_until"] == plan["reservation_until"]
                    else "wallet" if row["booking_id"] is None and plan["paid_until"] == plan["wallet_until"]
                    else "interval")
            row["stream_benchmark"] = stream_benchmark(row, session_id)
            if g.account["admin"] and row["game_app_id"] in (271590,3240220) and row["state"] == "READY":
                runtime = Path(app.root_path) / "runtime"
                if (runtime / "qa-owner-gta-native").is_file():
                    try:
                        native = json.loads((runtime / "owner-gta-qa" /
                                             f"{session_id}-summary.json").read_text())
                        age = datetime.now(timezone.utc).timestamp() - native["capturedAtEpoch"]
                        if 0 <= age <= 18:
                            row["qa_native_game"] = native
                    except (OSError, ValueError, TypeError, KeyError):
                        pass
            row["events"] = conn.execute("""SELECT state,detail,at FROM (
                SELECT id,state,detail,at FROM events WHERE session_id=%s
                ORDER BY id DESC LIMIT 20
            ) recent ORDER BY id""", (session_id,)).fetchall()
    if not row:
        abort(404)
    return row


@app.post("/api/sessions/<uuid:session_id>/ticket")
def browser_ticket(session_id):
    stream = os.environ.get("STREAM_ORIGIN", "")
    if (os.environ.get("PCG_PUBLIC_GATEWAY") == "1"
            and configured_pilot(os.environ.get("STREAM_SOCKETS")) == session_id
            and not public_pilot_enabled(stream, os.environ.get("PCG_PUBLIC_WEBRTC_PILOT"), session_id)):
        abort(403, "Sesiunea nu este disponibilă din această origine.")
    try:
        origin = secure_origin(stream)
        dashboard = secure_origin(os.environ["APP_ORIGIN"])
    except ValueError:
        abort(503, "Gateway-ul HTTPS nu este configurat.")
    if origin.hostname == dashboard.hostname and stream != os.environ["APP_ORIGIN"]:
        abort(503, "Originea gateway-ului nu este validă.")
    ticket = secrets.token_urlsafe(32)
    with db() as conn:
        if conn.execute("SELECT 1 FROM windows_customer_streams WHERE session_id=%s", (session_id,)).fetchone():
            abort(404, "Sesiunea folosește playerul Windows.")
        if not ready(conn, session_id, g.account["id"]):
            abort(404, "Sesiunea de streaming nu este disponibilă.")
        conn.execute("""DELETE FROM browser_grants WHERE expires_at <= clock_timestamp()""")
        conn.execute("""INSERT INTO browser_grants VALUES
            (%s,%s,%s,'ticket',clock_timestamp()+interval '45 seconds')""",
            (digest(ticket), session_id, digest(request.cookies[login_cookie()])))
    response = jsonify(ticket=ticket, exchange=(stream if origin == dashboard else session_origin(stream, session_id)) + f"/exchange/{session_id}")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/sessions/<uuid:session_id>/extend")
def extend_session(session_id):
    if not scheduling.enabled():
        abort(404)
    data = body()
    try:
        request_id = UUID(data.get("request_id", ""))
        seconds = scheduling.duration(data.get("duration_seconds"))
    except (ValueError, TypeError, AttributeError):
        abort(400, "Alege durata de prelungire.")
    try:
        with db() as conn:
            ends = scheduling.extend(conn,g.account["id"],session_id,request_id,seconds)
    except LookupError:
        abort(404)
    except (scheduling.Conflict, psycopg.errors.ExclusionViolation, psycopg.errors.UniqueViolation) as exc:
        with db() as conn:
            conn.execute("""INSERT INTO events(session_id,state,detail)
                SELECT id,'EXTENSION_REJECTED','Interval sau sold indisponibil'
                FROM sessions WHERE id=%s AND account_id=%s""", (session_id,g.account["id"]))
        abort(409, str(exc) if isinstance(exc,scheduling.Conflict) else "Intervalul a devenit indisponibil.")
    return jsonify(ends_at=ends)


@app.post("/api/sessions/<uuid:session_id>/stop")
def stop(session_id):
    with db() as conn:
        planned = scheduling.enabled()
        if planned:
            conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (g.account["id"],))
        session = conn.execute("SELECT state,booking_id FROM sessions WHERE id=%s AND account_id=%s FOR UPDATE",
                               (session_id, g.account["id"])).fetchone()
        if not session:
            abort(404)
        if session["state"] not in {"STOPPING", "CLEANING", "FAILED", "COMPLETED"}:
            transition(conn, session_id, "STOPPING", reason=VOLUNTARY_STOP_REASON)
        if planned and session["state"] == "REQUESTED":
            transition(conn,session_id,"CLEANING")
            settle(conn,session_id,"COMPLETED",cleanup_confirmed=True)
        conn.execute("DELETE FROM browser_grants WHERE session_id=%s", (session_id,))
    return {"ok": True}



@app.get("/api/admin/developer")
def developer_status():
    rig, gpu = developer_target()
    with db() as conn:
        machine = windows_developer.public(
            conn, rig=rig, gpu=gpu, account=g.account["id"])
    response = jsonify(configured=True, rig=rig, gpu=gpu, machine=machine)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/admin/developer/start")
def developer_start():
    rig, gpu = developer_target()
    with db() as conn:
        if scheduling.enabled():
            scheduling.lock(conn)
        try:
            row = windows_developer.start(
                conn, rig=rig, gpu=gpu, account=g.account["id"])
        except LookupError as error:
            abort(403, str(error))
        except RuntimeError as error:
            abort(409, str(error))
    response = jsonify(machine=windows_developer.serialize(row))
    response.headers["Cache-Control"] = "no-store"
    return response, 202


@app.post("/api/admin/developer/stop")
def developer_stop():
    rig, gpu = developer_target()
    with db() as conn:
        row = windows_developer.stop(
            conn, rig=rig, gpu=gpu, account=g.account["id"])
    response = jsonify(machine=windows_developer.serialize(row))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/admin/developer/restart")
def developer_restart():
    rig, gpu = developer_target()
    with db() as conn:
        try:
            row = windows_developer.restart(
                conn, rig=rig, gpu=gpu, account=g.account["id"])
        except LookupError as error:
            abort(404, str(error))
        except RuntimeError as error:
            abort(409, str(error))
    response = jsonify(machine=windows_developer.serialize(row))
    response.headers["Cache-Control"] = "no-store"
    return response, 202


@app.post("/api/admin/developer/prepare")
def developer_prepare():
    rig, gpu = developer_target()
    data = body()
    try:
        request_id = UUID(data.get("request_id", ""))
    except (ValueError, TypeError, AttributeError):
        abort(400, "Identificatorul de conectare este invalid.")
    peer = None
    if request.remote_addr in ("127.0.0.1", "::1"):
        peer = windows_customer_stream.public_peer(
            request.headers.get("X-PCG-Gateway-Peer"))
    proof = data.get("windows_ipv4_proof")
    if peer is None and proof is not None:
        login = request.cookies.get(login_cookie(), "")
        peer = windows_ipv4_proof.verify(proof, login, request_id)
    if peer is None:
        login = request.cookies.get(login_cookie(), "")
        challenge = windows_ipv4_proof.challenge(login, request_id) if (
            login and os.environ.get("APP_ORIGIN") == windows_ipv4_proof.ORIGIN) else None
        response = jsonify(
            error="Nu am putut confirma adresa IPv4 publică pentru conexiunea UDP directă.",
            ipv4_challenge=challenge,
        )
        response.headers["Cache-Control"] = "no-store"
        return response, 409
    with db() as conn:
        row = windows_developer.read(
            conn, rig=rig, gpu=gpu, account=g.account["id"])
        if row is None:
            abort(404, "Mașina virtuală nu a fost pornită.")
        try:
            updated = windows_developer.prepare_browser(
                conn, machine_id=row["id"], account=g.account["id"], peer=peer)
        except RuntimeError as error:
            abort(409, str(error))
    response = jsonify(machine=windows_developer.serialize(updated), peer=peer)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/admin/developer/signal", methods=["GET", "POST"])
def developer_signal():
    rig, gpu = developer_target()
    request.max_content_length = 72 * 1024
    submit = body() if request.method == "POST" else None
    try:
        with db() as conn:
            row = windows_developer.read(
                conn, rig=rig, gpu=gpu, account=g.account["id"])
            if row is None:
                abort(404, "Mașina virtuală nu a fost pornită.")
            result = windows_developer.browser(
                conn, machine_id=row["id"], account=g.account["id"], submit=submit)
            machine_id = row["id"]
    except LookupError:
        abort(404)
    except ValueError:
        abort(400, "Semnalizare media invalidă.")
    if result is None:
        abort(409, "Desktopul Windows nu este încă pregătit.")
    if request.method == "POST":
        return "", 204
    result["ice_servers"] = windows_turn.ice_servers(
        machine_id, lan=result["lan"], turn=False)
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/admin/developer/metrics")
def developer_metrics():
    rig, gpu = developer_target()
    data = body()
    with db() as conn:
        row = windows_developer.read(
            conn, rig=rig, gpu=gpu, account=g.account["id"])
        if row is None:
            abort(404, "Mașina virtuală nu există.")
        try:
            result = windows_developer.store_metrics(
                conn, machine_id=row["id"], account=g.account["id"],
                metrics=data.get("metrics"))
        except ValueError as error:
            abort(400, str(error))
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/admin/developer/desktop")
def developer_desktop():
    developer_target()
    response = app.make_response(render_template("developer-session.html"))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/admin/scheduling")
def scheduling_overview():
    if not scheduling.enabled():
        abort(404)
    with db() as conn:
        metrics = conn.execute("""SELECT
            (SELECT count(*) FROM gpu_bookings WHERE ends_at>now() AND released_at IS NULL) AS bookings,
            (SELECT count(*) FROM booking_events WHERE event='REALLOCATED') AS moved,
            (SELECT count(*) FROM session_extensions) AS extensions,
            (SELECT count(*) FROM events WHERE state='EXTENSION_REJECTED') AS rejected_extensions,
            (SELECT count(*) FROM events WHERE state='STARTUP_FAILURE') AS startup_failures,
            (SELECT count(*) FROM browser_rigs WHERE heartbeat<=clock_timestamp()-interval '20 seconds') AS offline,
            (SELECT count(*) FROM sessions WHERE state IN ('STOPPING','CLEANING')) AS cleaning,
            (SELECT count(*) FROM sessions WHERE state IN
                ('REQUESTED','ALLOCATING','STOPPING_MINER','PREPARING_GPU','CREATING_VM','BOOTING_VM','PREPARING_STREAM')) AS preparing
        """).fetchone()
    return jsonify(metrics)


@app.get("/api/admin/overview")
def overview():
    with db() as conn:
        accounts = conn.execute("""SELECT a.id,a.email,a.admin,coalesce(sum(l.delta),0) AS seconds
            FROM accounts a LEFT JOIN ledger l ON l.account_id=a.id GROUP BY a.id ORDER BY a.id""").fetchall()
        devices = gpu_inventory(conn)
        sessions = conn.execute("""SELECT s.id,s.rig,s.gpu,s.state,s.game_app_id,a.email,
            b.last_seen AS stream_last_seen, b.transport, v.status AS save_status,
            EXTRACT(epoch FROM (coalesce(s.ready_at,now())-s.requested_at))::integer AS startup_seconds
            FROM sessions s JOIN accounts a ON a.id=s.account_id
            LEFT JOIN browser_streams b ON b.session_id=s.id
            LEFT JOIN LATERAL (SELECT status FROM game_save_versions WHERE session_id=s.id
                               ORDER BY created_at DESC LIMIT 1) v ON true
            WHERE s.state NOT IN ('FAILED','COMPLETED')""").fetchall()
        builds = conn.execute("""SELECT rig,app_id,build,state FROM game_library_builds
                               ORDER BY rig,app_id,build""").fetchall()
    try:
        rig = sample(Path.cwd())
    except (OSError, ValueError, __import__("subprocess").SubprocessError):
        rig = {"online": False, "execution_enabled": False, "gpus": []}
    return {"accounts": accounts, "rig": rig, "devices": devices, "sessions": sessions, "builds": builds}


@app.get("/api/admin/incidents")
def admin_incidents():
    with db() as conn:
        incidents = conn.execute("""SELECT id,opened_at,updated_at,resolved_at,severity,status,
            category,title,summary,rig,gpu,vm,session_id,affected_users,interrupted_sessions,
            capacity_lost,capacity_remaining,refund_seconds,bonus_seconds,automated_actions,
            recovery_attempts,recovery_result,recommended_action,parent_incident_id,test_mode,
            last_reminded_at
            FROM incidents ORDER BY opened_at DESC LIMIT 200""").fetchall()
        rules = conn.execute("""SELECT code,cause_class,description,bonus_seconds,enabled,updated_at
            FROM compensation_rules ORDER BY code""").fetchall()
    return {"incidents": incidents, "compensation_rules": rules}


@app.get("/api/admin/alert-policy")
def alert_policy():
    with db() as conn:
        policy = conn.execute("SELECT * FROM alert_policy WHERE singleton=true").fetchone()
    return policy


@app.post("/api/admin/alert-policy")
def update_alert_policy():
    data = body()
    limits = {
        "heartbeat_timeout_seconds": (20, 300),
        "failure_grace_seconds": (30, 3600),
        "failure_sweeps": (1, 12),
        "recovery_grace_seconds": (0, 600),
        "recovery_sweeps": (1, 12),
        "reminder_seconds": (900, 86400),
        "flap_window_seconds": (300, 21600),
        "startup_grace_seconds": (0, 1800),
    }
    if set(data) != set(limits) or any(
            type(value) is not int or not minimum <= value <= maximum
            for key, (minimum, maximum) in limits.items()
            for value in (data.get(key),)):
        abort(400, "Politica de alertare conține valori invalide.")
    with db() as conn:
        previous = conn.execute("SELECT * FROM alert_policy WHERE singleton=true FOR UPDATE").fetchone()
        updated = conn.execute("""UPDATE alert_policy SET
            heartbeat_timeout_seconds=%s,failure_grace_seconds=%s,failure_sweeps=%s,
            recovery_grace_seconds=%s,recovery_sweeps=%s,reminder_seconds=%s,
            flap_window_seconds=%s,startup_grace_seconds=%s,updated_at=clock_timestamp()
            WHERE singleton=true RETURNING *""", tuple(data[key] for key in limits)).fetchone()
        serialized = lambda row: {
            key: value.isoformat() if hasattr(value, "isoformat") else value
            for key, value in row.items()
        }
        conn.execute("""INSERT INTO alert_policy_audit(previous_value,new_value,changed_by)
            VALUES (%s,%s,%s)""",
            (Jsonb(serialized(previous)), Jsonb(serialized(updated)), g.account["id"]))
    return updated


@app.post("/api/admin/incidents/<uuid:incident_id>/resolve")
def resolve_incident(incident_id):
    resolution = body().get("resolution")
    if not isinstance(resolution, str) or not 5 <= len(resolution.strip()) <= 500:
        abort(400, "Descrie rezolvarea în maximum 500 de caractere.")
    with db() as conn:
        row = conn.execute("""UPDATE incidents SET status='RESOLVED',
            resolved_at=coalesce(resolved_at,clock_timestamp()),updated_at=clock_timestamp(),
            recovery_result=%s WHERE id=%s AND status<>'RESOLVED' RETURNING id""",
            (resolution.strip(), incident_id)).fetchone()
        if not row:
            abort(409, "Incidentul nu există sau este deja rezolvat.")
        conn.execute("""INSERT INTO incident_notifications(incident_id,event)
            VALUES (%s,'RESOLVED') ON CONFLICT DO NOTHING""", (incident_id,))
    return {"ok": True}


@app.get("/api/admin/capacity")
def admin_capacity():
    with db() as conn:
        summary = conn.execute(f"""SELECT
            (SELECT count(*) FROM gpu_inventory) AS physical,
            (SELECT count(*) FROM gpu_inventory
             WHERE policy='MINING_ONLY') AS mining_only,
            (SELECT count(*) FROM browser_rigs
             WHERE heartbeat>clock_timestamp()-interval '20 seconds'
               AND {scheduling.commercial_rig_sql("browser_rigs")}
               AND NOT EXISTS (
                   SELECT 1 FROM gpu_inventory i
                   WHERE i.rig=browser_rigs.rig AND i.gpu=browser_rigs.gpu
                     AND i.policy<>'GAMING_AND_MINING')) AS healthy,
            (SELECT count(DISTINCT w.rig||':'||w.gpu) FROM windows_catalog_slots w
             JOIN browser_rigs r USING (rig,gpu)
             WHERE r.heartbeat>clock_timestamp()-interval '20 seconds'
               AND w.last_seen>clock_timestamp()-interval '30 seconds'
               AND w.state IN ('idle','busy')
               AND w.policy='GAMING_AND_MINING'
               AND {scheduling.commercial_rig_sql("r")}) AS commercial,
            (SELECT count(*) FROM windows_catalog_slots
             WHERE state='idle' AND policy='GAMING_AND_MINING'
               AND last_seen>clock_timestamp()-interval '30 seconds') AS idle,
            (SELECT count(*) FROM windows_catalog_slots
             WHERE last_seen>clock_timestamp()-interval '30 seconds'
               AND windows_licensed IS TRUE) AS licensed,
            (SELECT count(*) FROM windows_catalog_slots
             WHERE last_seen>clock_timestamp()-interval '30 seconds'
               AND windows_licensed IS FALSE) AS activation_required,
            (SELECT count(*) FROM sessions
             WHERE state IN ('READY','DISCONNECTED')) AS in_use,
            (SELECT count(*) FROM gpu_bookings
             WHERE released_at IS NULL AND ends_at>clock_timestamp()) AS reserved,
            (SELECT count(*) FROM gpu_bookings
             WHERE released_at IS NULL AND ends_at>clock_timestamp()
               AND starts_at<=clock_timestamp()+interval '40 minutes') AS reserved_soon,
            (SELECT count(*) FROM waitlist_entries WHERE status='WAITING') AS waiting,
            (SELECT count(*) FROM waitlist_entries WHERE status='OFFERED') AS offered
        """).fetchone()
        by_game = conn.execute("""SELECT app_id,count(*) AS gpus,
            count(*) FILTER (WHERE state='idle' AND last_seen>clock_timestamp()-interval '30 seconds') AS idle
            FROM windows_catalog_slots CROSS JOIN LATERAL unnest(apps) AS app_id
            GROUP BY app_id ORDER BY app_id""").fetchall()
        asset_states = conn.execute("""SELECT asset_kind,state,count(*) AS count
            FROM asset_health GROUP BY asset_kind,state ORDER BY asset_kind,state""").fetchall()
        licensing = conn.execute("""SELECT license_edition,license_code,windows_licensed,
              count(*) AS slots
            FROM windows_catalog_slots
            WHERE last_seen>clock_timestamp()-interval '30 seconds'
            GROUP BY license_edition,license_code,windows_licensed
            ORDER BY license_edition,license_code""").fetchall()
    summary["unavailable"] = max(
        0, summary["physical"] - summary["healthy"] - summary["mining_only"])
    summary["available"] = max(0, summary["commercial"] - summary["in_use"] - summary["reserved_soon"])
    return {"summary": summary, "by_game": by_game,
            "asset_states": asset_states, "licensing": licensing}


@app.post("/api/admin/compensation-rules/<code>")
def update_compensation_rule(code):
    bonus = body().get("bonus_seconds")
    if not re.fullmatch(r"[A-Z_]{3,64}", code):
        abort(400, "Regulă invalidă.")
    if type(bonus) is not int or not 0 <= bonus <= 14400 or bonus % 60:
        abort(400, "Bonusul trebuie să fie între 0 și 240 de minute, în pași de un minut.")
    with db() as conn:
        previous = conn.execute("""SELECT bonus_seconds FROM compensation_rules
            WHERE code=%s FOR UPDATE""", (code,)).fetchone()
        if not previous:
            abort(404, "Regula nu există.")
        conn.execute("""UPDATE compensation_rules SET bonus_seconds=%s,updated_at=clock_timestamp()
            WHERE code=%s""", (bonus, code))
        conn.execute("""INSERT INTO compensation_rule_audit
            (code,previous_bonus_seconds,bonus_seconds,changed_by)
            VALUES (%s,%s,%s,%s)""", (code, previous["bonus_seconds"], bonus, g.account["id"]))
    return {"ok": True, "code": code, "bonus_seconds": bonus}


@app.get("/api/admin/startup-metrics")
def startup_metrics():
    with db() as conn:
        transitions = conn.execute("""SELECT state,count(*) AS samples,
            round(percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_seconds)::numeric,3) AS p50,
            round(percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_seconds)::numeric,3) AS p95,
            round(max(duration_seconds)::numeric,3) AS maximum
            FROM session_transition_timings
            WHERE duration_seconds>=0 AND at>now()-interval '30 days'
              AND state IN ('ALLOCATING','STOPPING_MINER','PREPARING_GPU','CREATING_VM',
                            'BOOTING_VM','PREPARING_STREAM','READY','STOPPING','CLEANING')
            GROUP BY state ORDER BY state""").fetchall()
        totals = conn.execute("""SELECT
            count(*) FILTER (WHERE ready_at IS NOT NULL) AS ready_samples,
            round(percentile_cont(0.5) WITHIN GROUP (
              ORDER BY EXTRACT(epoch FROM ready_at-requested_at))::numeric,3) AS request_to_ready_p50,
            round(percentile_cont(0.95) WITHIN GROUP (
              ORDER BY EXTRACT(epoch FROM ready_at-requested_at))::numeric,3) AS request_to_ready_p95,
            round(max(EXTRACT(epoch FROM ready_at-requested_at))::numeric,3) AS request_to_ready_max,
            count(*) FILTER (WHERE ended_at IS NOT NULL) AS cleanup_samples,
            round(percentile_cont(0.5) WITHIN GROUP (
              ORDER BY EXTRACT(epoch FROM ended_at-stopping.at))::numeric,3) AS cleanup_p50,
            round(percentile_cont(0.95) WITHIN GROUP (
              ORDER BY EXTRACT(epoch FROM ended_at-stopping.at))::numeric,3) AS cleanup_p95,
            round(max(EXTRACT(epoch FROM ended_at-stopping.at))::numeric,3) AS cleanup_max
            FROM sessions s
            LEFT JOIN LATERAL (
              SELECT max(at) AS at FROM events
              WHERE session_id=s.id AND state='STOPPING'
            ) stopping ON true
            WHERE requested_at>now()-interval '30 days'
        """).fetchone()
    return {"window_days": 30, "totals": totals, "transitions": transitions}


@app.post("/api/admin/accounts")
def create_account():
    data = body()
    email, password = email_credentials(data)
    if password != data.get("password_confirmation"):
        abort(400, "Parolele trebuie să coincidă.")
    with db() as conn:
        account = conn.execute("""INSERT INTO accounts(username,password,email,access_state) VALUES (%s,%s,%s,'APPROVED')
            ON CONFLICT (email) DO NOTHING RETURNING id""",
            ("email-" + uuid4().hex, generate_password_hash(password), email)).fetchone()
        if not account:
            abort(409, "Există deja un cont cu această adresă de email.")
        conn.execute("""UPDATE accounts SET access_status='APPROVED',access_decided_at=clock_timestamp(),
            access_decided_by=%s,access_reason='Cont creat de administrator' WHERE id=%s""",
            (g.account["id"], account["id"]))
        conn.execute("""INSERT INTO account_access_status_audit
            (account_id,previous_status,status,reason,decided_by)
            VALUES (%s,'PENDING','APPROVED','Cont creat de administrator',%s)""",
            (account["id"], g.account["id"]))
    return {**account, "email_status": deliver_verification(account, email)}, 201


@app.post("/api/admin/credit")
def credit():
    data = body()
    account = data.get("account")
    if type(account) is not int or not 1 <= account < 2**63:
        abort(400, "Cont invalid")
    return credit_package(data, account, "Creditare administrativă")


@app.post("/api/wallet/purchase")
def purchase():
    if os.environ.get("PCG_COMMERCE_PAYMENTS") == "1" or os.environ.get("PCG_COMMERCE_SMS") == "1":
        abort(403, "Folosește secțiunea Timp de joc.")
    return credit_package(body(), g.account["id"], "Pachet gratuit")


def credit_package(data, account, reason):
    hours = data.get("hours")
    if type(hours) is not int or hours not in PACKAGES:
        abort(400, "Pachet invalid")
    try:
        key = UUID(data.get("request_id", ""))
    except (ValueError, TypeError, AttributeError):
        abort(400, "Identificator de cerere invalid")
    with db() as conn:
        if not conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,)).fetchone():
            abort(404, "Cont inexistent")
        if conn.execute("""SELECT 1 FROM qa_session_entitlements q JOIN accounts a ON a.id=q.account_id
            WHERE q.account_id=%s AND NOT a.admin""", (account,)).fetchone():
            abort(403, "Conturile QA nu folosesc portofelul.")
        prior = conn.execute("SELECT delta,kind,reason FROM ledger WHERE account_id=%s AND request_id=%s",
                             (account, key)).fetchone()
        description = f"{reason} · {hours} ore"
        if prior and (prior["delta"] != hours * 3600 or prior["kind"] != "CREDIT"
                      or (reason == "Pachet gratuit" and prior["reason"] != description)):
            abort(409, "Identificator reutilizat cu alte date")
        if not prior:
            if reason == "Pachet gratuit":
                remaining = public_free_remaining(conn, account)
                if remaining is not None and hours * 3600 > remaining:
                    abort(429, f"Contul permite până la {PUBLIC_FREE_HOURS} ore de acces acordat în 24 de ore.")
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,%s,'CREDIT',%s,%s)""", (account, hours*3600, description, key))
        return {"seconds": balance(conn, account)}


if __name__ == "__main__":
    import argparse
    import getpass
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    args = parser.parse_args()
    password = getpass.getpass("Parolă administrator: ")
    email = normalize_email(args.email)
    if not email or not 12 <= len(password) <= 128:
        parser.error("Email sau parolă invalidă")
    with db() as connection:
        connection.execute(Path(__file__).with_name("schema.sql").read_text())
        connection.execute("""INSERT INTO accounts
                           (username,password,admin,email,email_verified_at,access_status,
                            access_decided_at,access_reason)
                           VALUES (%s,%s,true,%s,now(),'APPROVED',now(),'Cont administrator inițial')""",
                           ("email-" + uuid4().hex, generate_password_hash(password), email))
