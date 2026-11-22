import hashlib
import json
import os
import re
import secrets
import smtplib
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, send_file
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash, generate_password_hash

from account_services import CATALOG, TERMS_VERSION, enqueue_access_notification, mail_enabled, normalize_email, registration_enabled, send_verification
import game_vault
import google_accounts
from inventory import sample
from browser_sessions import configured_pilot, compute_performance_available, gpu_available, lock_rig_capacity, public_pilot_enabled, ready, reserve, secure_origin, session_origin
from lifecycle import transition

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8192
PACKAGES = (2, 10, 50, 100)
PUBLIC_FREE_HOURS = 10
COMPUTE_PROFILES = {"standard": "4 vCPU · 16 GiB", "performance": "8 vCPU · 24 GiB"}

def available_packages():
    if os.environ.get("PCG_PUBLIC_GATEWAY") == "1":
        return tuple(hours for hours in PACKAGES if hours <= PUBLIC_FREE_HOURS)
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


def db():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def balance(conn, account):
    return conn.execute("SELECT coalesce(sum(delta),0) AS seconds FROM ledger WHERE account_id=%s",
                        (account,)).fetchone()["seconds"]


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


@app.before_request
def authenticate():
    if request.path == "/internal/game-save" or request.path.startswith("/internal/rig-worker/"):
        return
    if request.method == "POST" and request.headers.get("Origin") != os.environ["APP_ORIGIN"]:
        abort(403, "Origine invalidă")
    if request.path in {"/", "/cont", "/health", "/api/login", "/api/register", "/api/confirm-email",
                        "/api/resend-email", "/api/contact", "/confirma-email", "/termeni",
                        "/confidentialitate", "/cookies", "/contact", "/robots.txt", "/sitemap.xml", "/api/google/start",
                        "/auth/google/callback"} or request.path.startswith("/static/"):
        return
    if public_missing_page():
        return
    with db() as conn:
        g.account = conn.execute("""SELECT a.id, a.username, a.email, a.admin FROM accounts a
            JOIN login_tokens t ON t.account_id=a.id
            WHERE token_hash=%s AND expires_at>now()
              AND NOT EXISTS (SELECT 1 FROM account_access_requests r
                WHERE r.account_id=a.id AND r.approved_at IS NULL)""",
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


def public_missing_page():
    return (request.method in {"GET", "HEAD"} and request.url_rule is None
            and not request.path.startswith(("/api/", "/internal/", "/gaming/", "/static/", "/s/"))
            and "text/html" in request.headers.get("Accept", "").lower()
            and request.accept_mimetypes["text/html"] > 0)


def public_site_origin():
    origin = os.environ.get("APP_ORIGIN", "")
    if origin == "https://cloudgaming.ro":
        return origin, True
    return "https://192.0.2.20", False


PILOT_GAMES = {
    3240220: {"title": "GTA V Enhanced", "style": "enhanced",
              "description": "Ediția modernizată. În sesiunile compatibile, Vault sincronizează salvările de progres."},
    271590: {"title": "GTA V Legacy", "style": "legacy",
             "description": "Ediția clasică, cu propriile fișiere și opțiuni de salvare."},
}

LANDING_FAQ = (
    ("Ce este CloudGaming.ro?", "O platformă de test prin care folosești din browser un calculator de gaming aflat la distanță."),
    ("Am nevoie de un calculator performant?", "Jocul rulează pe infrastructura RTX. Dispozitivul tău trebuie să poată reda streamul fluid și să aibă o conexiune stabilă."),
    ("Pot să joc direct din browser?", "Da, pilotul oferă un player în browser pentru conturile autorizate. Recomandăm Chrome pentru testare."),
    ("Ce conexiune la internet îmi trebuie?", "Alege o conexiune stabilă. Întârzierile, variația lor și pierderile de pachete pot afecta fluiditatea chiar și când viteza de download este mare."),
    ("Pot folosi jocurile mele de pe Steam?", "Da, pentru titlurile oferite în catalog. Te autentifici în Steam din calculatorul virtual cu propriul cont."),
    ("Trebuie să cumpăr jocurile separat?", "Da, trebuie să deții licența corespunzătoare. Timpul de joc îți oferă acces la calculatorul de gaming."),
    ("Jocurile și salvările mele se păstrează?", "Instalările din catalog sunt pregătite pe server. Pentru GTA V Enhanced, Vault poate sincroniza progresul în sesiunile compatibile. Salvează în joc și închide-l înainte să închei sesiunea."),
    ("Ce plăci video folosesc sistemele?", "Pilotul folosește configurații NVIDIA GeForce RTX. În bibliotecă vezi plăcile alocabile pentru jocul și contul tău."),
    ("Pot juca de pe MacBook?", "Da, experiența în Chrome pe macOS a fost testată în pilot."),
    ("Pot utiliza mouse, tastatură sau controller?", "Mouse-ul și tastatura au fost testate. Compatibilitatea controllerelor rămâne în validare."),
    ("Există întârzieri între comandă și imagine?", "Da. Comenzile merg până la calculatorul de gaming, iar imaginea este capturată, transmisă și redată în browser."),
    ("Ce se întâmplă dacă pierd conexiunea?", "După o întrerupere scurtă, încearcă să revii la sesiunea activă din bibliotecă. Dacă fereastra de reconectare expiră, poate fi necesară o sesiune nouă."),
    ("Cum funcționează plata?", "Pilotul oferă pachete de timp gratuite. Tarifele și condițiile comerciale vor fi publicate la lansare."),
    ("Pot întrerupe sau prelungi o sesiune?", "Poți încheia sesiunea din player. Pentru sesiunile compatibile, poți adăuga timp din cont sau direct din player. Salvează înainte de a încheia."),
    ("Ce fac dacă nu sunt GPU-uri disponibile?", "Încearcă o altă placă eligibilă pentru același joc sau revino când se eliberează o configurație."),
    ("Cum sunt protejate datele și conturile mele?", "Autentificarea platformei folosește HTTPS, iar desktopul este autorizat per sesiune. Introdu datele Steam numai în fereastra oficială Steam din sesiune."),
)


def application_open():
    return registration_enabled() or os.environ.get("APP_ORIGIN") in {
        "https://192.0.2.20", "https://cloudgaming.ro",
    }


@app.get("/")
def landing():
    origin, indexable = public_site_origin()
    games = []
    gpu_count = None
    model_counts = {}
    hardware_order = ("rtx-5080", "rtx-4090", "rtx-4080")
    try:
        with db() as conn:
            for row in conn.execute("SELECT model, count(*) AS count FROM gpu_inventory GROUP BY model"):
                model = row["model"].removeprefix("NVIDIA GeForce ").removesuffix(" SUPER").lower().replace(" ", "-")
                model_counts[model] = model_counts.get(model, 0) + row["count"]
            installed = conn.execute("""SELECT DISTINCT app_id, build
                FROM game_library_builds WHERE state IN ('INSTALLED','READY')""").fetchall()
            available_builds = {(row["app_id"], row["build"]) for row in installed}
            games = [game for app_id, game in PILOT_GAMES.items()
                     if (app_id, game_vault.PILOT_BUILDS[app_id]) in available_builds]
            gpu_count = conn.execute("""SELECT count(*) AS count FROM browser_rigs r
                WHERE r.heartbeat > clock_timestamp() - interval '20 seconds'
                  AND (r.boot_passthrough_validated OR NOT EXISTS (SELECT 1 FROM gpu_inventory i
                    WHERE i.rig=r.rig AND i.gpu=r.gpu AND i.boot_vga))
                  AND EXISTS (SELECT 1 FROM game_library_builds l
                    WHERE l.rig=r.rig AND l.state IN ('INSTALLED','READY'))""").fetchone()["count"]
    except (psycopg.Error, KeyError):
        app.logger.warning("Landing catalog is temporarily unavailable")
    specs = {gpu["id"]: gpu for gpu in CATALOG}
    hardware = [dict(specs[model], count=model_counts.get(model)) for model in hardware_order]
    return render_template("landing.html", catalog=hardware, games=games, gpu_count=gpu_count,
                           faq=LANDING_FAQ, year=datetime.now(timezone.utc).year,
                           public_origin=origin, indexable=indexable, terms_version=TERMS_VERSION,
                           bookings_enabled=bookings_enabled(), registration_enabled=application_open(),
                           mail_configured=mail_enabled(), google_enabled=google_accounts.enabled())


@app.get("/cont")
def index():
    return render_template("index.html", dashboard=True, catalog=CATALOG, terms_version=TERMS_VERSION,
                           registration_enabled=registration_enabled() and mail_enabled(), bookings_enabled=bookings_enabled(),
                           public_admin=os.environ.get("PCG_PUBLIC_GATEWAY") == "1", packages=available_packages(),
                           free_hours_limit=PUBLIC_FREE_HOURS)


@app.get("/robots.txt")
def robots():
    origin, indexable = public_site_origin()
    blocked = "Disallow: /cont\nDisallow: /gaming/\nDisallow: /api/\nDisallow: /s/\nDisallow: /confirma-email"
    directives = f"{blocked}\nSitemap: {origin}/sitemap.xml" if indexable else "Disallow: /"
    return Response(f"User-agent: *\n{directives}\n", mimetype="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    origin, indexable = public_site_origin()
    pages = f"<url><loc>{origin}/</loc></url>" if indexable else ""
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{pages}</urlset>',
                    mimetype="application/xml")


@app.get("/health")
def health():
    with db() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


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
        account = conn.execute("""SELECT id,password,email_verified_at FROM accounts WHERE email=%s""",
                               (email,)).fetchone()
        if not account or not check_password_hash(account["password"], password):
            abort(401, "Date de conectare invalide")
        if not account["email_verified_at"]:
            abort(403, "Confirmă adresa din email înainte de conectare.")
        require_approval(conn, account["id"])
        return authenticated_response(conn, account["id"], jsonify(ok=True))


def require_approval(conn, account):
    if conn.execute("""SELECT 1 FROM account_access_requests WHERE account_id=%s
                       AND approved_at IS NULL""", (account,)).fetchone():
        abort(403, "Adresa ta este confirmată. Un administrator îți va analiza solicitarea înainte de activare.")


def authenticated_response(conn, account, response):
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM login_tokens WHERE expires_at<=now()")
    conn.execute("INSERT INTO login_tokens VALUES (%s,%s, now()+interval '12 hours')",
                 (digest(token), account))
    response.set_cookie(login_cookie(), token, max_age=43200, httponly=True,
                        secure=os.environ["APP_ORIGIN"].startswith("https://"), samesite="Strict")
    return response


def application_message(data):
    message = data.get("message")
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 1000:
        abort(400, "Scrie un mesaj de maximum 1.000 de caractere pentru administrator.")
    if data.get("terms") != TERMS_VERSION:
        abort(400, "Acceptă versiunea actuală a termenilor.")
    return message.strip()


@app.post("/api/register")
def register():
    if not application_open():
        abort(403, "Înscrierea este închisă.")
    data = body()
    email, password = email_credentials(data)
    if password != data.get("password_confirmation"):
        abort(400, "Parolele trebuie să coincidă.")
    message = application_message(data)
    if not public_login_admitted(email, "application"):
        abort(429, "Prea multe cereri. Încearcă din nou peste câteva minute.")
    with db() as conn:
        account = conn.execute("""INSERT INTO accounts(username,password,email,terms_version,terms_accepted_at)
            VALUES (%s,%s,%s,%s,now()) ON CONFLICT (email) DO NOTHING RETURNING id""",
            ("email-" + uuid4().hex, generate_password_hash(password), email, TERMS_VERSION)).fetchone()
        if account:
            conn.execute("INSERT INTO account_access_requests(account_id,message) VALUES (%s,%s)",
                         (account["id"], message))
    return {"ok": True, "email_status": deliver_verification(account, email)}, 202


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
    if signup and not application_open():
        abort(403, "Înscrierea este închisă.")
    message = application_message(data) if signup else None
    if not public_login_admitted("google", "oauth"):
        abort(429, "Prea multe încercări. Încearcă din nou peste câteva minute.")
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
        if conn.execute("""SELECT 1 FROM account_access_requests WHERE account_id=%s
                           AND approved_at IS NULL""", (account,)).fetchone():
            return finish("Adresa ta a fost confirmată prin Google. Un administrator îți va analiza solicitarea înainte de activare.")
        return finish(None, "/cont#jocuri", conn, account)


@app.get("/api/access-review")
def access_review():
    with db() as conn:
        if not g.account["admin"]:
            abort(403, "Nu ai dreptul să verifici cereri de acces.")
        return jsonify(conn.execute("""SELECT a.id,a.email,r.message,r.requested_at,
            a.email_verified_at IS NOT NULL AS verified
            FROM account_access_requests r JOIN accounts a ON a.id=r.account_id
            WHERE r.approved_at IS NULL ORDER BY verified DESC,r.requested_at, r.account_id LIMIT 100""").fetchall())


@app.post("/api/access-review/<int:account>/approve")
def approve_access(account):
    if not 1 <= account < 2**63:
        abort(400, "Cont invalid.")
    with db() as conn:
        if not g.account["admin"]:
            abort(403, "Nu ai dreptul să aprobi cereri de acces.")
        row = conn.execute("""UPDATE account_access_requests r SET approved_at=coalesce(r.approved_at,now()),
            approved_by=coalesce(r.approved_by,%s) FROM accounts a
            WHERE r.account_id=%s AND a.id=r.account_id AND a.email_verified_at IS NOT NULL RETURNING r.account_id""",
            (g.account["id"], account)).fetchone()
        if not row:
            abort(409, "Cererea nu există sau adresa de email nu a fost confirmată.")
    return {"ok": True}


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
    token, password = data.get("token"), data.get("password")
    if not isinstance(password, str) or not 12 <= len(password) <= 128:
        abort(400, "Introdu parola aleasă la crearea contului.")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        abort(400, "Link invalid sau expirat.")
    with db() as conn:
        record = conn.execute("""SELECT a.id,a.password FROM accounts a JOIN account_email_verifications v ON v.account_id=a.id
            WHERE v.token_hash=%s AND v.expires_at>now() AND a.email_verified_at IS NULL FOR UPDATE OF a""",
            (digest(token),)).fetchone()
        if not record or not check_password_hash(record["password"], password):
            abort(400, "Link invalid sau expirat ori parolă incorectă.")
        if not conn.execute("""DELETE FROM account_email_verifications
            WHERE account_id=%s AND token_hash=%s AND expires_at>now() RETURNING account_id""",
            (record["id"], digest(token))).fetchone():
            abort(400, "Link invalid sau expirat.")
        conn.execute("UPDATE accounts SET email_verified_at=now() WHERE id=%s", (record["id"],))
        pending = conn.execute("""SELECT 1 FROM account_access_requests
            WHERE account_id=%s AND approved_at IS NULL""", (record["id"],)).fetchone()
        if pending:
            enqueue_access_notification(conn, record["id"])
    return {"ok": True, "pending_approval": bool(pending)}


@app.get("/confirma-email")
def confirm_page():
    response = app.make_response(render_template("public.html", page="confirm"))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/termeni")
@app.get("/confidentialitate")
@app.get("/cookies")
@app.get("/contact")
def public_page():
    return render_template("public.html", page=request.path[1:], terms_version=TERMS_VERSION)


@app.post("/api/contact")
def contact():
    data = body()
    email = normalize_email(data.get("email"))
    message = data.get("message")
    if not email or not isinstance(message, str) or not 10 <= len(message.strip()) <= 3000:
        abort(400, "Adaugă o adresă validă și un mesaj de 10–3.000 de caractere.")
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
        if pilot:
            row = conn.execute("""SELECT state FROM sessions WHERE id=%s AND account_id=%s
                FOR UPDATE""", (pilot[0], g.account["id"])).fetchone()
            if row and row["state"] not in {"STOPPING", "CLEANING", "COMPLETED", "FAILED"}:
                transition(conn, pilot[0], "STOPPING", reason="Acces WebRTC revocat la deconectare")
        conn.execute("DELETE FROM login_tokens WHERE token_hash=%s",
                     (digest(request.cookies.get(login_cookie(), "")),))
    response = jsonify(ok=True)
    response.delete_cookie(login_cookie(), secure=os.environ["APP_ORIGIN"].startswith("https://"))
    return response


def gta_pilot_allowed():
    return g.account["username"] == game_vault.PILOT_ACCOUNT


def hostinger_pilot():
    sockets = os.environ.get("STREAM_SOCKETS")
    session = configured_pilot(sockets)
    if (session and g.account["username"] == game_vault.PILOT_ACCOUNT
            and os.environ.get("APP_ORIGIN") == "https://192.0.2.20"
            and public_pilot_enabled(os.environ["APP_ORIGIN"],
                                     os.environ.get("PCG_PUBLIC_WEBRTC_PILOT"), session)):
        return session, Path(sockets) / f"{session}.start"
    return None


@app.post("/api/pilot/rig3/play")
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
            abort(409, "Adaugă timp înainte de a porni pilotul.")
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
        return {"id": g.account["id"], "email": g.account["email"], "admin": g.account["admin"], "seconds": balance(conn, g.account["id"]), "packages": available_packages(),
                "free_package_remaining": public_free_remaining(conn, g.account["id"]),
                "gpu_available": gpu_available(conn), "performance_available": compute_performance_available(conn),
                "machine_disk": disk, "gta_pilot": gta_pilot_allowed(), "rig3_webrtc_pilot": bool(hostinger_pilot())}


def gpu_inventory(conn):
    return conn.execute("""SELECT i.rig,i.gpu,i.pci_bdf,i.model,i.last_audited_at, r.rig IS NOT NULL AND (i.boot_vga IS DISTINCT FROM true OR r.boot_passthrough_validated)
                AND (r.rig<>'rig1' OR (r.available AND r.heartbeat>clock_timestamp()-interval '20 seconds')) AS bookable,
            i.boot_vga,i.iommu_group,
            COALESCE(r.heartbeat > clock_timestamp()-interval '20 seconds', false) AS worker_online,
            CASE WHEN recent.host_metrics THEN i.temperature_c END AS temperature_c,
            CASE WHEN recent.host_metrics THEN i.power_w::double precision END AS power_w,
            CASE WHEN recent.host_metrics THEN i.utilization_pct END AS utilization_pct,
            CASE WHEN active.id IS NOT NULL THEN 'in_use'
                 WHEN i.boot_vga AND r.boot_passthrough_validated IS DISTINCT FROM true THEN 'blocked'
                 WHEN EXISTS (SELECT FROM gpu_bookings b WHERE b.rig=i.rig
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
        devices = [{key: gpu[key] for key in fields} for gpu in devices]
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


def booking_utc(value):
    try:
        at = datetime.fromisoformat(value)
        if at.utcoffset() is not None and not (at.second or at.microsecond):
            return at.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    abort(400, "Alege data și ora cu fus orar valid.")


@app.get("/api/bookings")
def bookings():
    with db() as conn:
        return jsonify(conn.execute("""SELECT b.id,b.rig,b.gpu,b.starts_at,b.ends_at,i.model,
            extract(epoch FROM b.ends_at-b.starts_at)::integer AS seconds,
            clock_timestamp()>=b.starts_at AND clock_timestamp()<b.ends_at AS can_start
            FROM gpu_bookings b LEFT JOIN gpu_inventory i USING (rig,gpu)
            WHERE b.account_id=%s ORDER BY b.starts_at DESC LIMIT 100""", (g.account["id"],)).fetchall())


@app.post("/api/bookings")
def book():
    if not bookings_enabled():
        abort(503, "Rezervările se activează după actualizarea gateway-ului de streaming.")
    data = body()
    rig, gpu = gpu_target(data)
    starts, ends = booking_utc(data.get("starts_at")), booking_utc(data.get("ends_at"))
    try:
        booking = UUID(data.get("request_id", ""))
    except (ValueError, TypeError, AttributeError):
        abort(400, "Identificator de cerere invalid.")
    duration = ends-starts
    if not timedelta(minutes=30) <= duration <= timedelta(hours=8):
        abort(400, "Rezervă între 30 de minute și 8 ore.")
    seconds = int(duration.total_seconds())
    account = g.account["id"]
    with db() as conn:
        conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))
        prior = conn.execute("SELECT * FROM gpu_bookings WHERE id=%s", (booking,)).fetchone()
        if prior:
            if (prior["account_id"], prior["rig"], prior["gpu"], prior["starts_at"], prior["ends_at"]) != (
                    account, rig, gpu, starts, ends):
                abort(409, "Identificator reutilizat cu alte date.")
            return {"id": booking, "seconds": seconds}
        if not gta_pilot_allowed():
            abort(403, "Rezervările sunt disponibile pentru conturile cu acces la sesiuni pilot.")
        now = conn.execute("SELECT clock_timestamp() AS at").fetchone()["at"]
        if not now+timedelta(minutes=15) <= starts <= now+timedelta(days=30):
            abort(400, "Alege un început la cel puțin 15 minute și cel mult 30 de zile în viitor.")
        if not conn.execute("""SELECT r.rig FROM browser_rigs r JOIN gpu_inventory i USING (rig,gpu)
            WHERE r.rig=%s AND r.gpu=%s AND (i.boot_vga IS DISTINCT FROM true OR r.boot_passthrough_validated)
              AND (r.rig<>'rig1' OR (r.available AND r.heartbeat>clock_timestamp()-interval '20 seconds')) FOR UPDATE OF r""", (rig, gpu)).fetchone():
            abort(409, "Placa nu este validată pentru rezervări.")
        lock_rig_capacity(conn, rig)
        if conn.execute("""SELECT 1 FROM gpu_bookings WHERE
            ((rig=%s AND starts_at < %s + interval '10 minutes'
              AND ends_at + interval '10 minutes' > %s)
             OR (account_id=%s AND starts_at < %s AND ends_at > %s)) LIMIT 1""",
            (rig, ends, starts, account, ends, starts)).fetchone():
            abort(409, "Interval ocupat. Păstrăm 10 minute între rezervările aceluiași rig.")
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
    with db() as conn:
        builds = conn.execute("""SELECT l.rig,l.app_id,l.build,l.physical_bytes,l.state,
            ARRAY(SELECT w.gpu FROM browser_rigs w WHERE w.rig=l.rig ORDER BY w.gpu) AS gpus
            FROM game_library_builds l ORDER BY l.app_id,l.rig,l.build""").fetchall()
    for build in builds:
        if not gta_pilot_allowed() or game_vault.PILOT_BUILDS.get(build["app_id"]) != build["build"]:
            build["gpus"] = []
    return jsonify(builds)


@app.get("/api/game-saves")
def game_saves():
    with db() as conn:
        return jsonify(game_vault.current_saves(conn, g.account["id"]))


def remote_seed(rig, session, restore, model):
    root = Path(__file__).resolve().parent
    env = dict(os.environ)
    env.update(PCG_RIG3_STEAM_EGRESS="1", PCG_GTA_RESTORE_STDIN="1" if restore else "0")
    try:
        result = subprocess.run(
            ["bash", "scripts/build-browser-seed.sh", f"--webrtc-{rig}-internet",
             session, os.environ["APP_ORIGIN"], model],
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
    if rig not in {"rig1", "rig3", "rig4"} or os.environ.get("PCG_PUBLIC_GATEWAY") == "1":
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
        "advance", "webrtc-ready", "state", "stop", "finalize", "seed", "commit-save",
    }:
        abort(400, "Unknown worker operation")
    if action == "advance" and args[-1:] == ["READY"]:
        abort(400, "Remote readiness must publish its WebRTC transport")
    from scripts.browser_worker_db import perform_on_device
    try:
        with db() as conn:
            if not conn.execute("SELECT 1 FROM gpu_inventory WHERE rig=%s AND gpu=%s",
                                (rig, gpu)).fetchone():
                abort(404)
            if action == "seed":
                if len(args) != 1 or perform_on_device(conn, rig, gpu, "state", args) != "ALLOCATING":
                    abort(409, "Guest seed requested outside allocation")
                machine = perform_on_device(conn, rig, gpu, "machine", args)
                if machine.get("game_app_id") not in game_vault.PILOT_BUILDS:
                    abort(409, "Missing game assignment")
                device = conn.execute("SELECT model FROM gpu_inventory WHERE rig=%s AND gpu=%s", (rig, gpu)).fetchone()
                if not device:
                    abort(409, "Inventarul GPU lipsește.")
                restore = (perform_on_device(conn, rig, gpu, "restore-seed", args)
                           if machine["game_app_id"] == game_vault.APP_ID else None)
            elif action == "commit-save":
                snapshot = payload.get("snapshot")
                if not isinstance(snapshot, dict):
                    abort(400, "Missing save snapshot")
                result = perform_on_device(conn, rig, gpu, action, args, snapshot=snapshot)
            else:
                result = perform_on_device(conn, rig, gpu, action, args)
    except LookupError:
        abort(404)
    except ValueError:
        abort(400, "Worker operation rejected")
    return remote_seed(rig, args[0], restore, device["model"]) if action == "seed" else jsonify(result)


@app.route("/internal/game-save", methods=["GET", "POST"])
def internal_game_save():
    token = request.headers.get("Authorization", "").removeprefix("Bearer ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        abort(401)
    request.max_content_length = game_vault.MAX_UPLOAD + 8192
    with db() as conn:
        session = conn.execute("""SELECT s.id,s.account_id,s.rig,s.state FROM game_save_grants g
            JOIN sessions s ON s.id=g.session_id WHERE g.token_hash=%s AND g.expires_at>now()
               AND s.game_app_id=%s AND s.state NOT IN ('COMPLETED','FAILED')""",
            (digest(token), game_vault.APP_ID)).fetchone()
        if not session:
            abort(403)
        if request.method == "GET":
            head = game_vault.latest(conn, session["account_id"])
            return {"id": head["id"] if head else None, "files":
                    game_vault.load(conn, session["account_id"], head["id"]) if head else {}}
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
        return jsonify(conn.execute("""SELECT id,state,game_app_id,requested_at,ready_at,ended_at,billed,disconnect_deadline,compute_profile FROM sessions WHERE account_id=%s
            ORDER BY requested_at DESC LIMIT 100""", (g.account["id"],)).fetchall())


@app.post("/api/sessions")
def start():
    data = body()
    profile = data.get("compute_profile", "standard")
    rig, gpu = gpu_target(data) if "rig" in data or "gpu" in data else (None, None)
    game_app_id = data.get("game_app_id")
    gta_pilot = game_app_id is not None
    if gta_pilot:
        if not gta_pilot_allowed() or type(game_app_id) is not int or game_app_id not in game_vault.PILOT_BUILDS:
            abort(403, "Pilotul GTA V este privat.")
        if profile != "standard":
            abort(400, "Pilotul GTA V folosește configurația dedicată.")
    game = (game_app_id, game_vault.PILOT_BUILDS[game_app_id]) if gta_pilot else None
    booking = None
    if data.get("booking_id") is not None:
        if not bookings_enabled():
            abort(503, "Rezervările se activează după actualizarea gateway-ului de streaming.")
        try:
            booking = UUID(data["booking_id"])
        except (ValueError, TypeError, AttributeError):
            abort(400, "Rezervare invalidă.")
    if not isinstance(profile, str) or profile not in COMPUTE_PROFILES:
        abort(400, "Profil de performanță necunoscut.")
    with db() as conn:
        account = g.account["id"]
        conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))
        if booking:
            slot = conn.execute("""SELECT rig,gpu FROM gpu_bookings
                WHERE id=%s AND account_id=%s AND starts_at<=clock_timestamp()
                  AND ends_at>clock_timestamp()""", (booking, account)).fetchone()
            if not slot:
                abort(409, "Poți porni rezervarea numai în intervalul confirmat.")
            if gta_pilot and rig and (rig, gpu) != (slot["rig"], slot["gpu"]):
                abort(409, "Jocul nu este disponibil pe placa rezervată.")
            rig, gpu = slot["rig"], slot["gpu"]
        elif balance(conn, account) <= 0:
            abort(409, "Sold insuficient")
        if conn.execute("""SELECT 1 FROM sessions WHERE account_id=%s
            AND state NOT IN ('COMPLETED','FAILED')""", (account,)).fetchone():
            abort(409, "Există deja o sesiune activă")
        try:
            stream = secure_origin(os.environ.get("STREAM_ORIGIN", ""))
            dashboard = secure_origin(os.environ["APP_ORIGIN"])
        except ValueError:
            abort(503, "Originea HTTPS de streaming nu este configurată.")
        if game and rig and not conn.execute(
            "SELECT 1 FROM game_library_builds WHERE rig=%s AND app_id=%s AND build=%s",
            (rig, *game),
        ).fetchone():
            abort(503, "Biblioteca GTA V nu este disponibilă.")
        session_id = uuid4()
        if not reserve(conn, session_id, account, performance=profile == "performance",
                       rig=rig, gpu=gpu, booking=booking, game=game):
            abort(503, "Niciun worker cu GPU eligibil nu este disponibil.")
        conn.execute("UPDATE sessions SET compute_profile=%s,game_app_id=%s WHERE id=%s",
                     (profile, game_app_id, session_id))
    return {"id": str(session_id), "state": "REQUESTED"}, 202


@app.get("/gaming/session/<uuid:session_id>")
def gaming(session_id):
    with db() as conn:
        owned = conn.execute("""SELECT coalesce(i.model,'RTX 4090') AS model, b.transport
            FROM sessions s LEFT JOIN gpu_inventory i USING (rig,gpu)
            LEFT JOIN browser_streams b ON b.session_id=s.id
            WHERE s.id=%s AND s.account_id=%s""", (session_id, g.account["id"])).fetchone()
    if not owned:
        abort(404)
    pilot = configured_pilot(os.environ.get("STREAM_SOCKETS")) == session_id
    allowed_public = public_pilot_enabled(os.environ.get("APP_ORIGIN"),
                                          os.environ.get("PCG_PUBLIC_WEBRTC_PILOT"), session_id)
    private_origin = os.environ.get("PCG_PRIVATE_GUEST_ORIGIN") if pilot and not allowed_public else None
    response = app.make_response(render_template("gaming.html", session_id=session_id,
        packages=available_packages(), model=owned["model"], webrtc_pilot=pilot or owned["transport"] == "webrtc",
        pilot_private_url=f"{private_origin}/gaming/session/{session_id}" if private_origin else None))
    response.headers["Cache-Control"] = "no-store"
    return response


def stream_benchmark(row):
    if row["state"] != "READY" or row["transport"] != "webrtc" or row["game_app_id"] is None:
        return None
    try:
        plan = json.loads((Path(__file__).resolve().parent / "runtime/stream-benchmark.json").read_text())
        if plan["username"] != g.account["username"] or datetime.now(timezone.utc) >= datetime.fromisoformat(plan["expires"]):
            return None
    except (OSError, KeyError, ValueError, TypeError):
        return None
    elapsed = (datetime.now(timezone.utc) - row["ready_at"]).total_seconds()
    target = plan.get("target")
    if target in (12000, 15000, 18000, 22000):
        return {"phase": "manual", "bitrate": target}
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
    plan = stream_benchmark(row) if row else None
    if not plan:
        abort(404)
    sample = body()
    fields = ("bitrateKbps", "decodedFps", "averageBufferMs", "averageFrameDecodeMs",
              "intervalLossPercent", "droppedSincePrevious", "jitterMs", "rttMs")
    values = {key: sample[key] for key in fields if type(sample.get(key)) in (int, float)
              and 0 <= sample[key] <= 1000000}
    if values:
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
            row["stream_benchmark"] = stream_benchmark(row)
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
        abort(403, "Acest pilot WebRTC se deschide exclusiv din dashboardul privat Tailscale.")
    try:
        origin = secure_origin(stream)
        dashboard = secure_origin(os.environ["APP_ORIGIN"])
    except ValueError:
        abort(503, "Gateway-ul HTTPS nu este configurat.")
    if origin.hostname == dashboard.hostname and stream != os.environ["APP_ORIGIN"]:
        abort(503, "Originea gateway-ului nu este validă.")
    ticket = secrets.token_urlsafe(32)
    with db() as conn:
        if not ready(conn, session_id, g.account["id"]):
            abort(404, "Sesiunea de streaming nu este disponibilă.")
        conn.execute("""DELETE FROM browser_grants WHERE expires_at <= clock_timestamp()""")
        conn.execute("""INSERT INTO browser_grants VALUES
            (%s,%s,%s,'ticket',clock_timestamp()+interval '45 seconds')""",
            (digest(ticket), session_id, digest(request.cookies[login_cookie()])))
    response = jsonify(ticket=ticket, exchange=(stream if origin == dashboard else session_origin(stream, session_id)) + f"/exchange/{session_id}")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/sessions/<uuid:session_id>/stop")
def stop(session_id):
    with db() as conn:
        session = conn.execute("SELECT state FROM sessions WHERE id=%s AND account_id=%s FOR UPDATE",
                               (session_id, g.account["id"])).fetchone()
        if not session:
            abort(404)
        if session["state"] not in {"STOPPING", "CLEANING", "FAILED", "COMPLETED"}:
            transition(conn, session_id, "STOPPING", reason="Închis din dashboard")
        conn.execute("DELETE FROM browser_grants WHERE session_id=%s", (session_id,))
    return {"ok": True}



@app.get("/api/admin/overview")
def overview():
    with db() as conn:
        accounts = conn.execute("""SELECT a.id,a.email,a.admin,coalesce(sum(l.delta),0) AS seconds
            FROM accounts a LEFT JOIN ledger l ON l.account_id=a.id GROUP BY a.id ORDER BY a.id""").fetchall()
        devices = gpu_inventory(conn)
        sessions = conn.execute("""SELECT s.id,s.rig,s.gpu,s.state,s.game_app_id,a.email,
            b.last_seen AS stream_last_seen, v.status AS save_status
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


@app.post("/api/admin/accounts")
def create_account():
    data = body()
    email, password = email_credentials(data)
    if password != data.get("password_confirmation"):
        abort(400, "Parolele trebuie să coincidă.")
    with db() as conn:
        account = conn.execute("""INSERT INTO accounts(username,password,email) VALUES (%s,%s,%s)
            ON CONFLICT (email) DO NOTHING RETURNING id""",
            ("email-" + uuid4().hex, generate_password_hash(password), email)).fetchone()
        if not account:
            abort(409, "Există deja un cont cu această adresă de email.")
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
                    abort(429, f"Pilotul public permite până la {PUBLIC_FREE_HOURS} ore gratuite în 24 de ore.")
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
        connection.execute("""INSERT INTO accounts(username,password,admin,email,email_verified_at)
                           VALUES (%s,%s,true,%s,now())""",
                           ("email-" + uuid4().hex, generate_password_hash(password), email))
