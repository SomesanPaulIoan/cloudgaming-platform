"""Transactional session lifecycle primitives for a future rig worker."""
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
    if target == "STOPPING":
        cutoff = min(now, verified_at) if verified_at else now
        if row["disconnect_deadline"]:
            cutoff = min(cutoff, row["disconnect_deadline"])
    row = conn.execute("""UPDATE sessions SET state=%s,
        ready_at=CASE WHEN %s='READY' THEN coalesce(ready_at,%s) ELSE ready_at END,
        disconnect_deadline=CASE WHEN %s='DISCONNECTED' THEN %s + interval '5 minutes'
                                 WHEN %s='READY' THEN NULL ELSE disconnect_deadline END,
        charge_until=%s, reason=coalesce(%s,reason)
        WHERE id=%s RETURNING *""",
        (target, target, now, target, now, target, cutoff, reason, session_id)).fetchone()
    conn.execute("INSERT INTO events(session_id,state,detail) VALUES (%s,%s,%s)",
                 (session_id, target, reason))
    return row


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
    if row["booking_id"] is None and row["ready_at"] and row["charge_until"]:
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
    return billed
