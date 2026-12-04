"""Fair waitlist and short-lived slot offers."""
from datetime import timedelta
import math
from uuid import uuid4

import scheduling

ACTIVE = ("WAITING", "OFFERED")
OFFER_TTL = timedelta(minutes=10)


def available_slots(conn, app_id):
    return conn.execute("""SELECT w.rig,w.gpu
        FROM windows_catalog_slots w JOIN browser_rigs r USING (rig,gpu)
        WHERE %s=ANY(w.apps) AND w.state='idle'
          AND w.last_seen>clock_timestamp()-interval '15 seconds'
          AND (r.available OR r.windows_catalog)
          AND r.heartbeat>clock_timestamp()-interval '20 seconds'
        ORDER BY w.rig,w.gpu""", (app_id,)).fetchall()


def expire(conn, account=None):
    params = ()
    condition = ""
    if account is not None:
        condition = " AND account_id=%s"
        params = (account,)
    conn.execute(f"""UPDATE waitlist_entries SET status='EXPIRED'
        WHERE status='OFFERED' AND offer_expires_at<=clock_timestamp(){condition}""", params)


def enqueue(conn, account, app_id, *, priority=0):
    expire(conn, account)
    existing = conn.execute("""SELECT * FROM waitlist_entries
        WHERE account_id=%s AND status IN ('WAITING','OFFERED') FOR UPDATE""",
        (account,)).fetchone()
    if existing:
        if priority > existing["priority"] and existing["status"] == "WAITING":
            conn.execute("UPDATE waitlist_entries SET priority=%s WHERE id=%s",
                         (priority, existing["id"]))
            existing = dict(existing, priority=priority)
        return existing
    return conn.execute("""INSERT INTO waitlist_entries(id,account_id,game_app_id,priority)
        VALUES (%s,%s,%s,%s) RETURNING *""", (uuid4(), account, app_id, priority)).fetchone()


def rank(conn, entry):
    return conn.execute("""SELECT count(*) AS count FROM waitlist_entries
        WHERE game_app_id=%s AND status='WAITING'
          AND (priority>%s OR (priority=%s AND (requested_at< %s
               OR (requested_at=%s AND id<%s))))""",
        (entry["game_app_id"], entry["priority"], entry["priority"],
         entry["requested_at"], entry["requested_at"], entry["id"])).fetchone()["count"] + 1


def status(conn, account):
    expire(conn, account)
    entry = conn.execute("""SELECT * FROM waitlist_entries
        WHERE account_id=%s AND status IN ('WAITING','OFFERED')
        ORDER BY requested_at DESC LIMIT 1""", (account,)).fetchone()
    if not entry:
        return None
    slots = available_slots(conn, entry["game_app_id"])
    entry_rank = rank(conn, entry) if entry["status"] == "WAITING" else 0
    estimate = 0 if entry["status"] == "OFFERED" else int(
        math.ceil(max(0, entry_rank - 1) / max(1, len(slots))) * 30 * 60)
    return {**entry, "position": entry_rank,
            "estimated_wait_seconds": estimate, "available_slots": len(slots)}


def cancel(conn, account):
    expire(conn, account)
    row = conn.execute("""UPDATE waitlist_entries SET status='CANCELLED'
        WHERE account_id=%s AND status IN ('WAITING','OFFERED') RETURNING id""",
        (account,)).fetchone()
    return bool(row)


def offer_next(conn):
    """Offer one healthy slot to the highest-priority eligible waiting account."""
    expire(conn)
    candidates = conn.execute("""SELECT w.* FROM waitlist_entries w
        WHERE w.status='WAITING' AND w.priority>=0
        ORDER BY w.priority DESC,w.requested_at,w.id
        LIMIT 20""").fetchall()
    current = scheduling.now(conn)
    for entry in candidates:
        locked = conn.execute("""SELECT * FROM waitlist_entries
            WHERE id=%s AND status='WAITING' FOR UPDATE SKIP LOCKED""",
            (entry["id"],)).fetchone()
        if not locked:
            continue
        for slot in available_slots(conn, locked["game_app_id"]):
            if conn.execute("""SELECT 1 FROM waitlist_entries
                WHERE status='OFFERED' AND rig=%s AND gpu=%s
                  AND offer_expires_at>clock_timestamp() LIMIT 1""",
                (slot["rig"], slot["gpu"])).fetchone():
                continue
            gpu_scope = scheduling.parallel_gpu(slot["rig"], slot["gpu"])
            if not scheduling.session_slot_free(conn, locked["account_id"],
                                                slot["rig"], gpu_scope):
                continue
            if scheduling.booking_conflicts(conn, locked["account_id"], slot["rig"],
                                            current, current + OFFER_TTL, gpu=slot["gpu"]):
                continue
            conn.execute("""UPDATE waitlist_entries SET status='OFFERED',rig=%s,gpu=%s,
                offered_at=clock_timestamp(),offer_expires_at=clock_timestamp()+(%s * interval '1 second')
                WHERE id=%s""", (slot["rig"], slot["gpu"],
                                int(OFFER_TTL.total_seconds()), locked["id"]))
            conn.execute("""INSERT INTO waitlist_notifications(entry_id)
                VALUES (%s) ON CONFLICT DO NOTHING""", (locked["id"],))
            return conn.execute("SELECT * FROM waitlist_entries WHERE id=%s",
                                (locked["id"],)).fetchone()
    return None


def claimable(conn, account, app_id):
    expire(conn, account)
    return conn.execute("""SELECT * FROM waitlist_entries
        WHERE account_id=%s AND game_app_id=%s AND status='OFFERED'
          AND offer_expires_at>clock_timestamp() FOR UPDATE""",
        (account, app_id)).fetchone()


def mark_started(conn, entry_id):
    conn.execute("""UPDATE waitlist_entries SET status='STARTED',started_at=clock_timestamp()
        WHERE id=%s AND status='OFFERED'""", (entry_id,))
