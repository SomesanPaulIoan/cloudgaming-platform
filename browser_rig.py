"""Control-plane contract for a trusted local hardware worker.

Only the worker announces inspected GPUs and reports completed external operations.
Run every call in the caller's transaction.
"""
from uuid import uuid4

from lifecycle import settle, transition


def announce(conn, rig, gpu, *, available, performance_enabled=False):
    conn.execute("""INSERT INTO browser_rigs(rig,gpu,available,performance_enabled) VALUES (%s,%s,%s,%s)
        ON CONFLICT (rig,gpu) DO UPDATE SET available=excluded.available,
        heartbeat=clock_timestamp(),performance_enabled=excluded.performance_enabled""",
        (rig, gpu, available, performance_enabled))


def claim(conn, rig, gpu):
    row = conn.execute("""SELECT s.id FROM sessions s JOIN browser_streams b ON b.session_id=s.id
        WHERE s.rig=%s AND s.gpu=%s AND s.state='REQUESTED'
        AND s.game_app_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM windows_customer_streams w WHERE w.session_id=s.id)
        FOR UPDATE OF s SKIP LOCKED LIMIT 1""", (rig, gpu)).fetchone()
    if row:
        return transition(conn, row["id"], "ALLOCATING")
    booking = conn.execute("""SELECT b.* FROM gpu_bookings b
        WHERE b.rig=%s AND b.gpu=%s AND b.game_app_id IS NOT NULL
          AND b.released_at IS NULL
          AND b.starts_at<=clock_timestamp()+interval '5 minutes'
          AND b.ends_at>clock_timestamp()
          AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.booking_id=b.id
                          AND s.state NOT IN ('FAILED','COMPLETED'))
          AND (SELECT count(*) FROM sessions s WHERE s.booking_id=b.id AND s.state='FAILED') < 2
        ORDER BY b.starts_at,b.id FOR UPDATE SKIP LOCKED LIMIT 1""",
        (rig, gpu)).fetchone()
    if booking:
        session = uuid4()
        conn.execute("""INSERT INTO sessions
            (id,account_id,rig,gpu,booking_id,game_app_id,state,protected_until)
            VALUES (%s,%s,%s,%s,%s,%s,'REQUESTED',%s)""",
            (session, booking["account_id"], rig, gpu, booking["id"],
             booking["game_app_id"], booking["ends_at"]))
        conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))
        conn.execute("INSERT INTO events(session_id,state) VALUES (%s,'REQUESTED')", (session,))
        conn.execute("INSERT INTO booking_events(booking_id,event) VALUES (%s,'PREPARING')",
                     (booking["id"],))
        return transition(conn, session, "ALLOCATING")
    import scheduling
    scheduling.prepare_due(conn, rig, gpu)
    prepared = conn.execute("""SELECT s.id FROM sessions s JOIN browser_streams b ON b.session_id=s.id
        WHERE s.rig=%s AND s.gpu=%s AND s.state='REQUESTED' AND s.game_app_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM windows_customer_streams w WHERE w.session_id=s.id)
        FOR UPDATE OF s SKIP LOCKED LIMIT 1""", (rig, gpu)).fetchone()
    if prepared:
        return transition(conn, prepared["id"], "ALLOCATING")
    return None


def advance(conn, rig, gpu, session, state, *, stream_ready=False, transport=None):
    row = conn.execute("""SELECT s.state,b.transport FROM sessions s JOIN browser_streams b ON b.session_id=s.id
        WHERE s.id=%s AND s.rig=%s AND s.gpu=%s FOR UPDATE OF s""",
        (session, rig, gpu)).fetchone()
    if not row:
        raise LookupError("Session not assigned to this rig")
    if state == "READY" and row["state"] == "READY" and stream_ready:
        if transport is not None and transport != row["transport"]:
            raise ValueError("Published transport differs from retry")
        return transition(conn, session, state)
    if state == "READY" and (not stream_ready or row["state"] != "PREPARING_STREAM"):
        raise ValueError("Requires guest readiness and streaming health")
    if state in {"COMPLETED", "FAILED"}:
        # Commit settlement separately with the account lock acquired first.
        raise ValueError("Finish through finish() after cleanup")
    if transport is not None:
        if state != "READY" or transport not in {"websocket", "webrtc"}:
            raise ValueError("Transport can only be published with guest readiness")
        conn.execute("UPDATE browser_streams SET transport=%s WHERE session_id=%s",
                     (transport, session))
    return transition(conn, session, state)


def finish(conn, rig, gpu, session, terminal, *, cleanup_confirmed):
    assigned = conn.execute("""SELECT 1 FROM sessions s JOIN browser_streams b ON b.session_id=s.id
        WHERE s.id=%s AND s.rig=%s AND s.gpu=%s""", (session, rig, gpu)).fetchone()
    if not assigned:
        raise LookupError("Session not assigned to this rig")
    return settle(conn, session, terminal, cleanup_confirmed=cleanup_confirmed)
