"""Signaling for an explicitly provisioned Windows Game-Only session."""
from uuid import UUID

from lifecycle import EDGES, transition
from windows_pilot_signaling import media_endpoint

ACTIVE = ("PREPARING_STREAM", "READY", "DISCONNECTED")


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


def browser(conn, session, account, submit=None, *, login_hash=None):
    row = conn.execute("""SELECT w.generation,w.offer,w.answer,w.revoked_at,w.login_hash,s.state,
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
        return {"generation": row["generation"], "offer": row["offer"],
                "answered": row["answer"] is not None, "candidate_ipv4": row["candidate_ipv4"],
                "lan": row["lan"]}
    value = sdp(submit.get("answer"))
    if generation(submit.get("generation")) != row["generation"] or not row["offer"]:
        return None
    if not login_hash or row["answer"] not in (None, value) or row["login_hash"] not in (None, login_hash):
        return None
    if not conn.execute("""SELECT 1 FROM login_tokens WHERE token_hash=%s
        AND account_id=%s AND expires_at>clock_timestamp()""", (login_hash, account)).fetchone():
        return None
    media_endpoint(value, row["candidate_ipv4"], lan=row["lan"])
    conn.execute("UPDATE windows_customer_streams SET answer=%s,login_hash=%s WHERE session_id=%s",
                 (value, login_hash, session))
    return {}


def worker(conn, rig, gpu, session, payload):
    session = UUID(session)
    row = conn.execute("""SELECT w.generation,w.offer,w.answer,w.revoked_at,s.state,
        host(w.candidate_ipv4) AS candidate_ipv4,w.lan,
        d.paid_until>clock_timestamp() AND
        (d.access_from IS NULL OR d.access_from<=clock_timestamp()) AS within_schedule,
        (w.answer IS NULL OR EXISTS (SELECT 1 FROM login_tokens t WHERE t.token_hash=w.login_hash
          AND t.account_id=s.account_id AND t.expires_at>clock_timestamp())) AS browser_authorized
        FROM windows_customer_streams w JOIN sessions s ON s.id=w.session_id
        JOIN session_access_deadline d ON d.id=s.id
        WHERE s.id=%s AND s.rig=%s AND s.gpu=%s AND s.game_app_id=3240220
        FOR UPDATE OF s,w""", (session, rig, gpu)).fetchone()
    if not row:
        raise LookupError("No Windows stream assigned to this worker")
    operation = payload.get("operation")
    if operation not in ("claim", "publish", "poll", "revoke", "ready"):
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
            offer=NULL,answer=NULL,login_hash=NULL WHERE session_id=%s""", (session,))
        if "STOPPING" in EDGES.get(row["state"], ()):
            transition(conn, session, "STOPPING", reason="Fluxul Windows a fost închis")
        return {}
    if row["revoked_at"] or row["state"] not in ACTIVE or not row["within_schedule"] or not row["browser_authorized"]:
        return None
    if operation == "poll":
        return {"answer": row["answer"], "candidate_ipv4": row["candidate_ipv4"], "lan": row["lan"]}
    if operation == "publish":
        offer = sdp(payload.get("offer"))
        if row["state"] != "PREPARING_STREAM" or row["offer"] not in (None, offer):
            return None
        conn.execute("UPDATE windows_customer_streams SET offer=%s WHERE session_id=%s", (offer, session))
    elif not row["answer"] or row["state"] not in ("PREPARING_STREAM", "READY"):
        return None
    else:
        # The assigned worker calls this only after verifying the live media path.
        transition(conn, session, "READY")
        conn.execute("UPDATE browser_streams SET last_seen=clock_timestamp() WHERE session_id=%s", (session,))
    return {}
