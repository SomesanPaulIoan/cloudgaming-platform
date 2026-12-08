"""Signaling for an explicitly provisioned Windows Game-Only session."""
from ipaddress import IPv4Address, IPv6Address, ip_address
import os
from uuid import UUID

from lifecycle import EDGES, transition
from staging_topology import RIG_SLOTS
from windows_pilot_signaling import media_endpoint
import windows_turn
import windows_games

ACTIVE = ("PREPARING_STREAM", "READY", "DISCONNECTED")


def customer_media_endpoint(answer, peer, *, lan):
    if windows_turn.configured() is None:
        return (media_endpoint(answer, peer, lan=lan),)
    return windows_turn.media_endpoints(answer, peer, lan=lan)


def private_slots(account, app_id=3240220):
    if os.environ.get("PCG_WINDOWS_CUSTOMER_STREAM") != "1":
        return ()
    # Account approval is enforced once, fail-closed, by the authenticated
    # application gate. Commercial catalog access must not depend on a second
    # account allowlist kept in deployment configuration.
    if type(account) is not int or account < 1:
        return ()
    rigs = tuple(filter(None, os.environ.get(
        "PCG_WINDOWS_CUSTOMER_RIGS",
        os.environ.get("PCG_WINDOWS_CUSTOMER_RIG", ""),
    ).split(",")))
    if not rigs or any(rig not in RIG_SLOTS for rig in rigs):
        return ()
    if app_id not in windows_games.CATALOG_APP_IDS:
        return ()
    if not game_build(app_id):
        return ()
    result = []
    for rig in dict.fromkeys(rigs):
        configured = os.environ.get(
            f"PCG_WINDOWS_CUSTOMER_GPUS_{rig.upper()}",
            os.environ.get("PCG_WINDOWS_CUSTOMER_GPUS",
                           os.environ.get("PCG_WINDOWS_CUSTOMER_GPU", "")),
        )
        healthy = {slot.uuid for slot in RIG_SLOTS[rig].values() if not slot.quarantine_reason}
        result.extend((rig, gpu) for gpu in dict.fromkeys(configured.split(",")) if gpu in healthy)
    return tuple(result)


def cs2_build():
    return game_build(730)


def game_build(app_id, default=None):
    if app_id not in windows_games.GAMES:
        return None
    if app_id == 730:
        value = os.environ.get("PCG_WINDOWS_CS2_BUILD", default or "")
    else:
        fallback = default or windows_games.GAMES[app_id].build
        value = os.environ.get(f"PCG_WINDOWS_APP_{app_id}_BUILD", fallback)
    return value if value and len(value) <= 15 and value.isascii() and value.isdecimal() else None


def private_slot(account):
    return next(iter(private_slots(account)), None)

def persistent_account(account):
    configured = os.environ.get(
        "PCG_WINDOWS_PERSISTENT_ACCOUNTS",
        os.environ.get("PCG_WINDOWS_PERSISTENT_ACCOUNT", ""),
    ).split(",")
    return str(account) in configured and private_slot(account) is not None

def public_peer(value):
    try:
        peer = ip_address(value or "")
    except ValueError:
        return None
    if isinstance(peer, IPv6Address):
        peer = peer.ipv4_mapped
    return str(peer) if isinstance(peer, IPv4Address) and peer.is_global and not peer.is_multicast else None


def sdp(value):
    if not isinstance(value, str) or len(value.encode()) > 65536 or "\x00" in value:
        raise ValueError("Invalid WebRTC description")
    lines = value.splitlines()
    if not lines or lines[0] != "v=0" or sum(line.startswith("m=video ") for line in lines) != 1:
        raise ValueError("Invalid WebRTC media description")
    return value


def generation(value):
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise ValueError("Invalid signaling generation")
    return value


def pending(conn, rig, gpu):
    """Return only a due Windows lease for the authenticated GPU."""
    return conn.execute("""SELECT s.id,w.generation,s.account_id,s.game_app_id AS app_id,
        s.planned_seconds,
        coalesce(s.start_request_payload->>'windows_mode' = 'setup',false) AS setup,
        coalesce(s.start_request_payload->>'qa_pattern' = 'true',false) AS qa_pattern,
        coalesce((s.start_request_payload->>'qa_pattern_width')::int,2560)
            AS qa_pattern_width,
        coalesce((s.start_request_payload->>'qa_pattern_height')::int,1440)
            AS qa_pattern_height
        FROM windows_customer_streams w JOIN sessions s ON s.id=w.session_id
        JOIN session_access_deadline d ON d.id=s.id
        WHERE s.rig=%s AND s.gpu=%s AND s.game_app_id = ANY(%s)
          AND s.state='REQUESTED' AND w.revoked_at IS NULL
          AND d.paid_until>clock_timestamp()
          AND (d.access_from IS NULL OR d.access_from<=clock_timestamp())
        ORDER BY s.requested_at,s.id LIMIT 1""",
        (rig, gpu, sorted(windows_games.CATALOG_APP_IDS))).fetchone()


def browser(conn, session, account, submit=None, *, login_hash=None):
    row = conn.execute("""SELECT w.generation,w.phase,w.offer,w.answer,w.revoked_at,w.login_hash,s.state,
        host(w.candidate_ipv4) AS candidate_ipv4,w.lan,
        d.paid_until>clock_timestamp() AND
          (d.access_from IS NULL OR d.access_from<=clock_timestamp()) AS within_schedule
        FROM windows_customer_streams w JOIN sessions s ON s.id=w.session_id
        JOIN session_access_deadline d ON d.id=s.id
        WHERE s.id=%s AND s.account_id=%s FOR UPDATE OF s,w""", (session, account)).fetchone()
    if not row:
        raise LookupError("No owned Windows stream")
    if row["revoked_at"] or row["state"] not in ACTIVE or not row["within_schedule"]:
        return None
    if submit is None:
        return {"generation": row["generation"], "phase": row["phase"], "offer": row["offer"],
                "answered": row["answer"] is not None, "candidate_ipv4": row["candidate_ipv4"],
                "lan": row["lan"]}
    if submit.get("operation") == "launch":
        if generation(submit.get("generation")) != row["generation"] or row["phase"] != "lobby" or not login_hash:
            return None
        conn.execute("UPDATE windows_customer_streams SET launch_requested=true WHERE session_id=%s", (session,))
        return {}
    if submit.get("operation") == "retry":
        if (generation(submit.get("generation")) != row["generation"] or row["state"] not in ACTIVE
                or not row["answer"] or not login_hash or login_hash != row["login_hash"]):
            return None
        conn.execute("UPDATE windows_customer_streams SET retry_requested=true WHERE session_id=%s", (session,))
        return {}
    if submit.get("operation") == "frame":
        if (generation(submit.get("generation")) != row["generation"] or row["phase"] != "game"
                or not row["answer"] or not login_hash or login_hash != row["login_hash"]):
            return None
        conn.execute("UPDATE windows_customer_streams SET observed_frame=true WHERE session_id=%s", (session,))
        return {}
    value = sdp(submit.get("answer"))
    if generation(submit.get("generation")) != row["generation"] or not row["offer"]:
        return None
    if not login_hash or row["answer"] not in (None, value) or row["login_hash"] not in (None, login_hash):
        return None
    if not conn.execute("""SELECT 1 FROM login_tokens WHERE token_hash=%s
        AND account_id=%s AND expires_at>clock_timestamp()""", (login_hash, account)).fetchone():
        return None
    customer_media_endpoint(value, row["candidate_ipv4"], lan=row["lan"])
    conn.execute("UPDATE windows_customer_streams SET answer=%s,login_hash=%s WHERE session_id=%s",
                 (value, login_hash, session))
    return {}


def worker(conn, rig, gpu, session, payload):
    session = UUID(session)
    row = conn.execute("""SELECT w.generation,w.phase,w.offer,w.answer,w.revoked_at,w.observed_frame,
        w.retry_requested,w.launch_requested,s.state,
        host(w.candidate_ipv4) AS candidate_ipv4,w.lan,
        d.paid_until>clock_timestamp() AND
        (d.access_from IS NULL OR d.access_from<=clock_timestamp()) AS within_schedule,
        (w.answer IS NULL OR EXISTS (SELECT 1 FROM login_tokens t WHERE t.token_hash=w.login_hash
          AND t.account_id=s.account_id AND t.expires_at>clock_timestamp())) AS browser_authorized
        FROM windows_customer_streams w JOIN sessions s ON s.id=w.session_id
        JOIN session_access_deadline d ON d.id=s.id
        WHERE s.id=%s AND s.rig=%s AND s.gpu=%s AND s.game_app_id = ANY(%s)
        FOR UPDATE OF s,w""",
        (session, rig, gpu, sorted(windows_games.CATALOG_APP_IDS))).fetchone()
    if not row:
        raise LookupError("No Windows stream assigned to this worker")
    operation = payload.get("operation")
    if operation not in ("claim", "publish", "poll", "revoke", "ready", "select-phase"):
        raise ValueError("Invalid Windows signaling operation")
    if generation(payload.get("generation")) != row["generation"]:
        return None
    if operation == "claim":
        if row["revoked_at"] or not row["within_schedule"] or row["state"] != "REQUESTED":
            return None
        transition(conn, session, "ALLOCATING")
        return {}
    if operation == "revoke":
        conn.execute("""UPDATE windows_customer_streams SET revoked_at=coalesce(revoked_at,now()),
            offer=NULL,answer=NULL,login_hash=NULL,observed_frame=false,retry_requested=false,launch_requested=false WHERE session_id=%s""", (session,))
        if "STOPPING" in EDGES.get(row["state"], ()):
            transition(conn, session, "STOPPING", reason="Fluxul Windows a fost închis")
        return {}
    if row["revoked_at"] or row["state"] not in ACTIVE or not row["within_schedule"] or not row["browser_authorized"]:
        return None
    if operation == "select-phase":
        phase = payload.get("phase")
        if phase not in ("auth", "game", "lobby"):
            raise ValueError("Invalid Windows capture phase")
        if row["state"] == "DISCONNECTED" and phase != "game":
            return None
        if phase == "lobby" and row["state"] != "READY":
            return None
        if row["phase"] == "lobby" and phase != "lobby" and not row["launch_requested"]:
            return None
        if phase == "auth" and row["phase"] == "game" and row["offer"]:
            return None
        if not row["offer"] and phase == row["phase"]:
            return {"generation": row["generation"]}
        updated = conn.execute("""UPDATE windows_customer_streams SET phase=%s,
            generation=generation+1,offer=NULL,answer=NULL,login_hash=NULL,observed_frame=false,
            retry_requested=false,launch_requested=false
            WHERE session_id=%s RETURNING generation""", (phase, session)).fetchone()
        return updated
    if operation == "poll":
        answer = row["answer"]
        endpoints = []
        if answer:
            endpoints = customer_media_endpoint(answer, row["candidate_ipv4"], lan=row["lan"])
        return {"answer": answer, "candidate_ipv4": row["candidate_ipv4"], "lan": row["lan"],
                "media_endpoints": [{"ip": ip, "port": port} for ip, port in endpoints],
                "observed_frame": row["observed_frame"], "retry_requested": row["retry_requested"],
                "launch_requested": row["launch_requested"]}
    if operation == "publish":
        offer = sdp(payload.get("offer"))
        if row["phase"] == "lobby" or row["offer"] not in (None, offer):
            return None
        conn.execute("UPDATE windows_customer_streams SET offer=%s WHERE session_id=%s", (offer, session))
    elif row["phase"] != "game" or not row["answer"] or not row["observed_frame"]:
        return None
    else:
        # The assigned worker calls this only after verifying the live media path.
        transition(conn, session, "READY")
        conn.execute("UPDATE browser_streams SET last_seen=clock_timestamp() WHERE session_id=%s", (session,))
    return {}
