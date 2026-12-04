"""Control-plane contract for a trusted local hardware worker.

Only the worker announces inspected GPUs and reports completed external operations.
Run every call in the caller's transaction.
"""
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
