"""Game-first preview, activated only for QA administrators."""
import os
import base64
import hmac
from time import monotonic, time
import re
from ipaddress import IPv4Address
from uuid import uuid4
import psycopg
import requests
from flask import Blueprint, abort, g, jsonify, make_response, render_template, request
import steam_link

bp = Blueprint("gaming_v2", __name__)


def guard(*, callback=False):
    if os.environ.get("PCG_V2_QA") != "1":
        abort(404)
    if not callback and not g.account["admin"]:
        abort(404)


def pilot_settings():
    if os.environ.get("PCG_V2_WINDOWS_PILOT_ENABLED") != "1":
        return None
    if not g.account["admin"] or g.account["username"] != os.environ.get("PCG_V2_WINDOWS_PILOT_OWNER"):
        return None
    deadline = os.environ.get("PCG_V2_WINDOWS_PILOT_UNTIL", "")
    if deadline and (not deadline.isdecimal() or int(deadline) <= time()):
        return None
    peer = os.environ.get("PCG_V2_WINDOWS_PILOT_PEER_IPV4", "")
    stun = os.environ.get("PCG_V2_WINDOWS_PILOT_STUN", "")
    try:
        ip = IPv4Address(peer)
    except ValueError:
        return None
    if not ip.is_global or ip.is_multicast or not re.fullmatch(r"stun:[A-Za-z0-9.-]+:[0-9]{1,5}", stun):
        return None
    direct_peer = os.environ.get("PCG_V2_WINDOWS_PILOT_DIRECT_IPV4")
    direct_stun = os.environ.get("PCG_V2_WINDOWS_PILOT_DIRECT_STUN", "")
    try:
        direct = IPv4Address(direct_peer) if direct_peer else None
    except ValueError:
        direct = None
    if (os.environ.get("PCG_V2_WINDOWS_PILOT_RELAY") != "1" or not direct or
            not direct.is_global or direct.is_multicast or direct == ip or
            not re.fullmatch(r"stun:[A-Za-z0-9.-]+:[0-9]{1,5}", direct_stun)):
        direct = None
    return {"peer": peer, "stun": stun, "direct_peer": str(direct) if direct else "",
            "direct_stun": direct_stun if direct else ""}


def pilot_relay_credentials(job, peer):
    key = os.environ.get("PCG_V2_WINDOWS_PILOT_TURN_SECRET", "")
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        abort(503, "Relay-ul pilot nu este configurat.")
    username = f"{int(job['expires_at'].timestamp())}:{job['session_id']}"
    credential = base64.b64encode(hmac.digest(key.encode(), username.encode(), "sha1")).decode()
    return {"urls": f"turn:{peer}:27050?transport=udp", "username": username, "credential": credential}


@bp.get("/qa/windows-pilot")
def windows_player():
    guard()
    settings = pilot_settings()
    if settings is None:
        abort(404)
    return render_template("v2-windows-pilot.html",
                           input_enabled=os.environ.get("PCG_V2_WINDOWS_PILOT_INPUT") == "1",
                           data_channel=os.environ.get("PCG_V2_WINDOWS_PILOT_DATA_CHANNEL") == "1",
                           media_profiles=os.environ.get("PCG_V2_WINDOWS_PILOT_MEDIA_PROFILES") == "1",
                           relay_enabled=os.environ.get("PCG_V2_WINDOWS_PILOT_RELAY") == "1",
                           **settings)


@bp.after_request
def private(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex"
    return response


@bp.get("/qa/catalog")
def catalog():
    from app import db
    guard()
    with db() as conn:
        games = conn.execute("""SELECT g.*, f.app_id IS NOT NULL AS favorite,
            CASE WHEN l.library_status='visible' AND l.synced_at>now()-interval '24 hours' THEN g.app_id=ANY(l.library_app_ids) END AS owned
            FROM v2_games g LEFT JOIN v2_favorites f ON f.app_id=g.app_id AND f.account_id=%s
            LEFT JOIN v2_steam_links l ON l.account_id=%s ORDER BY added_at DESC,title""",
            (g.account["id"], g.account["id"])).fetchall()
        steam = conn.execute("""SELECT steam_id,library_status,synced_at,
            CASE WHEN synced_at>now()-interval '24 hours' THEN profile_name END AS profile_name,
            CASE WHEN synced_at>now()-interval '24 hours' THEN avatar_url END AS avatar_url,
            (synced_at IS NULL OR synced_at<now()-interval '24 hours') AND
            (sync_requested_at IS NULL OR sync_requested_at<now()-interval '5 minutes') AS sync_due
            FROM v2_steam_links
            WHERE account_id=%s""", (g.account["id"],)).fetchone()
        seats = conn.execute("""SELECT rig,slot,mode,changed_at FROM v2_windows_seats
                ORDER BY rig,slot""").fetchall() if os.environ.get("PCG_V2_WINDOWS_SEATS") == "1" else ()
    return render_template("v2-catalog.html", games=games, steam=steam, seats=seats,
                           windows_pilot=pilot_settings() is not None,
                           library_enabled=bool(os.environ.get("PCG_STEAM_WEB_API_KEY")),
                           steam_enabled=os.environ["APP_ORIGIN"].startswith("https://"),
                           auto_sync=os.environ.get("PCG_STEAM_AUTO_SYNC") == "1")


@bp.post("/qa/windows-input")
def windows_input():
    from uuid import UUID
    from app import body, db
    from windows_pilot_input import submit
    from windows_pilot_signaling import SignalingConflict

    guard()
    if (pilot_settings() is None or os.environ.get("PCG_V2_WINDOWS_PILOT_INPUT") != "1" or
            os.environ.get("PCG_V2_WINDOWS_PILOT_DATA_CHANNEL") == "1"):
        abort(404)
    data = body()
    try:
        generation = data["generation"]
        if type(generation) is not int or not 1 <= generation <= 2147483647:
            raise ValueError
        with db() as conn:
            submit(conn, g.account["id"], UUID(data["session_id"]), generation, data,
                   arrived_at=request.environ.get("cloudgaming.input_arrived_at", monotonic()))
    except (KeyError, TypeError, ValueError, AttributeError):
        abort(400, "Input invalid.")
    except SignalingConflict:
        abort(409, "Sesiunea de input nu este activă.")
    return "", 204


@bp.post("/qa/windows-signal")
def windows_signal():
    """Authenticated control plane. Media setup remains a local seat operation."""
    from uuid import UUID
    from app import body, db
    import windows_pilot_signaling as signaling

    guard()
    owner = os.environ.get("PCG_V2_WINDOWS_PILOT_OWNER")
    if not owner or g.account["username"] != owner:
        abort(404)
    data = body()
    action = data.get("action")
    relay = os.environ.get("PCG_V2_WINDOWS_PILOT_RELAY") == "1"
    try:
        profile = data.get("media_profile") if action in {"start", "restart"} else None
        if profile is not None and (
            not isinstance(profile, str) or profile not in signaling.MEDIA_PROFILES or
            os.environ.get("PCG_V2_WINDOWS_PILOT_MEDIA_PROFILES") != "1"
        ):
            abort(400, "Profil media invalid.")
        if action in {"start", "answer"} or profile == signaling.GOLDEN_PROFILE:
            settings = pilot_settings()
            if settings is None:
                abort(404)
            if profile == signaling.GOLDEN_PROFILE and relay and not settings["direct_peer"]:
                abort(400, "Traseul direct GOLDEN PERFORMANCE nu este configurat.")
        with db() as conn:
            if action == "start":
                job = signaling.start(conn, g.account["id"], profile or "synchronized")
                state = signaling.active(conn, g.account["id"], job["session_id"])
                return jsonify(**job, answered=bool(state["answer"]), media_profile=state["media_profile"],
                               relay=pilot_relay_credentials(job, settings["peer"]) if relay else None)
            session_id = UUID(data["session_id"])
            account_id = g.account["id"]
            if action == "drained":
                row = conn.execute("""
                    SELECT released_at IS NOT NULL AS drained FROM v2_windows_pilot_signal
                    WHERE session_id=%s AND account_id=%s
                """, (session_id, account_id)).fetchone()
                return jsonify(drained=row is None or row["drained"])
            if action == "revoke":
                if not signaling.revoke(conn, account_id, session_id):
                    abort(404)
                return "", 204
            if action == "offer":
                row = signaling.active(conn, account_id, session_id)
                if row is None:
                    abort(404)
                return jsonify(generation=row["generation"], offer=row["offer"], media_profile=row["media_profile"])
            if action == "answer" and type(data.get("generation")) is int:
                def authorize_media(sdp, selected):
                    if selected == signaling.GOLDEN_PROFILE:
                        return signaling.media_endpoint(sdp, settings["direct_peer"] if relay else settings["peer"])
                    return signaling.media_endpoint(sdp, settings["peer"], relay=relay,
                                                    direct_peer=settings["direct_peer"])

                signaling.answer(conn, account_id, session_id, data["generation"], data["sdp"],
                                 authorize_media=authorize_media)
                return "", 204
            if action == "restart" and type(data.get("generation")) is int:
                return jsonify(generation=signaling.restart(conn, account_id, session_id, data["generation"], profile))
    except (ValueError, KeyError, TypeError, AttributeError):
        abort(400, "Date de semnalizare invalide.")
    except signaling.SignalingConflict as exc:
        return jsonify(error=str(exc)), 409
    abort(400, "Acțiune de semnalizare invalidă.")


@bp.post("/qa/catalog")
def save_catalog_game():
    from app import body, db
    guard()
    data = body()
    text_limits = {"title": 120, "description": 1200, "genre": 60}
    if any(not isinstance(data.get(field), str) or not 0 < len(data[field].strip()) <= limit
           for field, limit in text_limits.items()):
        return jsonify(error="Completează titlul, descrierea și genul jocului."), 400
    app_id = data.get("app_id")
    launcher = data.get("launcher")
    if (type(app_id) is not int or not 0 < app_id <= 2147483647 or
            launcher not in ("steam", "steam-rockstar") or type(data.get("free_to_play")) is not bool):
        return jsonify(error="Verifică AppID-ul Steam și configurația jocului."), 400

    # Readiness and rights are controlled independently of editable metadata.
    with db() as conn:
        game = conn.execute("""
            INSERT INTO v2_games(app_id,title,description,genre,launcher,free_to_play,state)
            VALUES (%s,%s,%s,%s,%s,%s,'LICENSE_PENDING')
            ON CONFLICT(app_id) DO UPDATE SET title=excluded.title,
                description=excluded.description, genre=excluded.genre,
                launcher=excluded.launcher, free_to_play=excluded.free_to_play
            WHERE v2_games.state <> 'AVAILABLE'
            RETURNING app_id,state
        """, (app_id, *(data[field].strip() for field in text_limits),
              launcher, data["free_to_play"])).fetchone()
    if not game:
        return jsonify(error="Jocul este publicat. Retrage-l înainte de a modifica profilul."), 409
    return jsonify(game)


@bp.post("/api/v2/favorite/<int:app_id>")
def favorite(app_id):
    from app import body, db
    guard()
    selected = body().get("selected")
    if type(selected) is not bool:
        abort(400)
    with db() as conn:
        if not conn.execute("SELECT 1 FROM v2_games WHERE app_id=%s", (app_id,)).fetchone():
            abort(404)
        if selected:
            conn.execute("INSERT INTO v2_favorites VALUES (%s,%s) ON CONFLICT DO NOTHING",
                         (g.account["id"], app_id))
        else:
            conn.execute("DELETE FROM v2_favorites WHERE account_id=%s AND app_id=%s",
                         (g.account["id"], app_id))
    return jsonify(selected=selected)


@bp.post("/api/v2/steam/start")
def steam_start():
    import secrets
    from app import db, digest, login_cookie
    guard()
    origin = os.environ["APP_ORIGIN"]
    if not origin.startswith("https://"):
        abort(503, "Conectarea Steam necesită HTTPS.")
    token = secrets.token_urlsafe(32)
    with db() as conn:
        conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (g.account["id"],))
        if conn.execute("SELECT 1 FROM v2_steam_links WHERE account_id=%s", (g.account["id"],)).fetchone():
            abort(409, "Deconectează mai întâi contul Steam.")
        conn.execute("DELETE FROM v2_steam_challenges WHERE expires_at<now() OR account_id=%s",
                     (g.account["id"],))
        conn.execute("""INSERT INTO v2_steam_challenges VALUES
            (%s,%s,%s,now()+interval '10 minutes')""",
            (digest(token),g.account["id"],digest(request.cookies[login_cookie()])))
    return jsonify(url=steam_link.authorization_url(origin, token))


@bp.get("/auth/steam/callback")
def steam_callback():
    # Steam's cross-site redirect cannot carry the application's Strict cookie.
    # The same-origin script subsequently POSTs the assertion with that cookie.
    guard(callback=True)
    response = make_response(render_template("v2-steam-return.html"))
    response.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
    return response


@bp.post("/api/v2/steam/verify")
def steam_verify():
    from app import body, db, digest, login_cookie
    guard()
    data = body()
    state = data.get("state")
    if not isinstance(state,str) or not re.fullmatch(r"[\w-]{43}",state,flags=re.ASCII):
        abort(400, "Cerere Steam invalidă.")
    challenge = (digest(state),g.account["id"],digest(request.cookies[login_cookie()]))
    with db() as conn:
        if not conn.execute("""SELECT 1 FROM v2_steam_challenges WHERE token_hash=%s
            AND account_id=%s AND login_hash=%s AND expires_at>now()""",challenge).fetchone():
            abort(403, "Reconectează Steam din catalog.")
    try:
        steam_id, nonce = steam_link.verify(data.get("fields"), os.environ["APP_ORIGIN"], state)
    except ValueError:
        abort(400, "Răspunsul Steam este invalid sau a expirat.")
    except requests.RequestException:
        abort(503, "Steam nu poate fi contactat momentan.")
    try:
        with db() as conn:
            conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (g.account["id"],))
            if not conn.execute("""DELETE FROM v2_steam_challenges WHERE token_hash=%s
                AND account_id=%s AND login_hash=%s AND expires_at>now()
                AND EXISTS (SELECT 1 FROM login_tokens t WHERE t.token_hash=login_hash AND t.expires_at>now())
                RETURNING token_hash""",
                challenge).fetchone():
                abort(403, "Cererea Steam a expirat.")
            conn.execute("DELETE FROM v2_steam_nonces WHERE expires_at<now()")
            conn.execute("INSERT INTO v2_steam_nonces VALUES (%s,now()+interval '15 minutes')",(nonce,))
            conn.execute("INSERT INTO v2_steam_links(account_id,steam_id) VALUES (%s,%s)",
                         (g.account["id"],steam_id))
    except psycopg.errors.UniqueViolation:
        abort(409, "Asocierea Steam nu este disponibilă.")
    return jsonify(linked=True)


@bp.post("/api/v2/steam/unlink")
def steam_unlink():
    from app import db
    guard()
    with db() as conn:
        conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (g.account["id"],))
        conn.execute("DELETE FROM v2_steam_challenges WHERE account_id=%s", (g.account["id"],))
        conn.execute("DELETE FROM v2_steam_links WHERE account_id=%s", (g.account["id"],))
    return jsonify(linked=False)


def sync_account(account, key):
    """Single refresh shared by explicit and periodic requests."""
    from app import db
    token = uuid4()
    with db() as conn:
        row = conn.execute("""UPDATE v2_steam_links SET sync_requested_at=now(), sync_token=%s
            WHERE account_id=%s AND (sync_requested_at IS NULL OR
                sync_requested_at < now()-interval '5 minutes') RETURNING steam_id""",
            (token, account)).fetchone()
        if not row:
            return None
        catalog_ids = [game["app_id"] for game in conn.execute("SELECT app_id FROM v2_games")]
    app_ids = steam_link.owned_games(row["steam_id"], key, catalog_ids) if catalog_ids else []
    try:
        name, avatar = steam_link.public_profile(row["steam_id"], key)
    except (ValueError, RuntimeError, requests.RequestException):
        name, avatar = None, None
    status = "visible" if app_ids is not None else "unavailable"
    with db() as conn:
        updated = conn.execute("""UPDATE v2_steam_links SET library_status=%s,
            library_app_ids=%s,synced_at=now(),sync_token=NULL,profile_name=%s,avatar_url=%s
            WHERE account_id=%s AND sync_token=%s RETURNING account_id""",
            (status, app_ids or [], name, avatar, account, token)).fetchone()
        if not updated:
            raise LookupError("Asocierea Steam s-a schimbat.")
    return status


@bp.post("/api/v2/steam/sync")
def steam_sync():
    guard()
    key = os.environ.get("PCG_STEAM_WEB_API_KEY")
    if not key:
        abort(503, "Sincronizarea Steam nu este configurată.")
    try:
        status = sync_account(g.account["id"], key)
    except LookupError:
        abort(409, "Asocierea Steam s-a schimbat.")
    except (ValueError, RuntimeError, requests.RequestException):
        abort(503, "Nu am putut sincroniza biblioteca Steam. Încearcă mai târziu.")
    if status is None:
        abort(429, "Conectează contul Steam sau așteaptă cinci minute.")
    return jsonify(status=status)
