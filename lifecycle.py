"""Transactional session lifecycle primitives for a future rig worker."""
from datetime import timedelta
import os

from incidents import record_booking_failure, record_session_failure


EDGES = {
    "REQUESTED": {"ALLOCATING", "STOPPING"},
    "ALLOCATING": {"STOPPING_MINER", "PREPARING_GPU", "STOPPING"},
    "STOPPING_MINER": {"PREPARING_GPU", "STOPPING"},
    "PREPARING_GPU": {"CREATING_VM", "STOPPING"},
    "CREATING_VM": {"BOOTING_VM", "STOPPING"},
    "BOOTING_VM": {"PREPARING_STREAM", "STOPPING"},
    "PREPARING_STREAM": {"READY", "STOPPING"},
    "READY": {"DISCONNECTED", "STOPPING"},
    "DISCONNECTED": {"READY", "STOPPING"},
    "STOPPING": {"CLEANING"},
    "CLEANING": {"COMPLETED", "FAILED"},
}


def reconnect_grace():
    seconds = int(os.environ.get("PCG_RECONNECT_GRACE_SECONDS","300"))
    if not 30 <= seconds <= 900:
        raise ValueError("PCG_RECONNECT_GRACE_SECONDS must be between 30 and 900")
    return timedelta(seconds=seconds)


def transition(conn, session_id, target, *, verified_at=None, reason=None):
    """Call in a transaction. STOPPING fixes the cutoff before asynchronous cleanup."""
    row = conn.execute("SELECT * FROM sessions WHERE id=%s FOR UPDATE", (session_id,)).fetchone()
    if not row:
        raise LookupError("Missing session")
    previous = row["state"]
    if previous == target:
        return row
    if target not in EDGES.get(previous, ()):
        raise ValueError(f"Invalid transition {previous} -> {target}")
    now = conn.execute("SELECT clock_timestamp() AS at").fetchone()["at"]
    cutoff = row["charge_until"]
    if target == "READY" and row.get("planned_seconds") and not row["ready_at"]:
        conn.execute("UPDATE sessions SET protected_until=least(protected_until,%s) WHERE id=%s",
                     (now+timedelta(seconds=row["planned_seconds"]), session_id))
    if target == "STOPPING":
        cutoff = min(now, verified_at) if verified_at else now
        if row.get("protected_until"):
            deadline = conn.execute("SELECT paid_until FROM session_access_deadline WHERE id=%s",
                                    (session_id,)).fetchone()["paid_until"]
            if deadline:
                cutoff = min(cutoff, deadline)
        if row["disconnect_deadline"]:
            cutoff = min(cutoff, row["disconnect_deadline"])
    row = conn.execute("""UPDATE sessions SET state=%s,
        ready_at=CASE WHEN %s='READY' THEN coalesce(ready_at,%s) ELSE ready_at END,
        disconnect_deadline=CASE WHEN %s='DISCONNECTED' THEN %s + %s
                                 WHEN %s='READY' THEN NULL ELSE disconnect_deadline END,
        charge_until=%s, reason=coalesce(%s,reason)
        WHERE id=%s RETURNING *""",
        (target, target, now, target, now, reconnect_grace(), target, cutoff, reason, session_id)).fetchone()
    conn.execute("INSERT INTO events(session_id,state,detail) VALUES (%s,%s,%s)",
                 (session_id, target, reason))
    return row


VOLUNTARY_STOP_REASON = "Închis din dashboard"


def settle(conn, session_id, terminal, *, cleanup_confirmed):
    if terminal not in {"COMPLETED", "FAILED"} or not cleanup_confirmed:
        raise ValueError("Terminal settlement requires confirmed cleanup")
    account = conn.execute("SELECT account_id FROM sessions WHERE id=%s", (session_id,)).fetchone()
    if not account:
        raise LookupError("Missing session")
    account = account["account_id"]
    conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))
    row = transition(conn, session_id, terminal)
    if row["ended_at"] is not None:
        return row["billed"]
    elapsed = 0
    if not row.get("qa_entitlement_account") and row["booking_id"] is None and row["ready_at"] and row["charge_until"]:
        elapsed = max(0, int((row["charge_until"] - row["ready_at"]).total_seconds()))
    available = conn.execute("SELECT coalesce(sum(delta),0) AS seconds FROM ledger WHERE account_id=%s",
                             (account,)).fetchone()["seconds"]
    billed = min(elapsed, max(0, available))
    if billed:
        conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,session_id,request_id)
            VALUES (%s,%s,'SESSION','Consum sesiune',%s,%s)""",
            (account, -billed, session_id, session_id))
    conn.execute("UPDATE sessions SET ended_at=clock_timestamp(), billed=%s WHERE id=%s",
                 (billed, session_id))
    if terminal == "FAILED":
        record_session_failure(conn, row, billed)
        failed_attempts = conn.execute("""SELECT count(*) AS count FROM sessions
            WHERE booking_id=%s AND state='FAILED'""", (row["booking_id"],)).fetchone()["count"] \
            if row["booking_id"] else 0
        if row["booking_id"] and row["ready_at"] is None and failed_attempts >= 2:
            record_booking_failure(conn, row["booking_id"])
    if row["booking_id"]:
        released = conn.execute("""UPDATE gpu_bookings SET released_at=clock_timestamp()
            WHERE id=%s AND game_app_id IS NOT NULL AND released_at IS NULL
              AND EXISTS (SELECT 1 FROM events WHERE session_id=%s AND state='STOPPING' AND detail=%s)
            RETURNING id""", (row["booking_id"], session_id, VOLUNTARY_STOP_REASON)).fetchone()
        if released:
            conn.execute("INSERT INTO booking_events(booking_id,event) VALUES (%s,'RELEASED')",
                         (released["id"],))
    return billed
