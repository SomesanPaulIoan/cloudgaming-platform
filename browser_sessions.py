"""Browser admission and presence on the existing PostgreSQL lifecycle."""
import hashlib
import os
from pathlib import Path
import stat
from urllib.parse import urlsplit
from uuid import UUID

from lifecycle import transition


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def configured_pilot(sockets):
    if not sockets:
        return None
    marker = Path(sockets) / "rig3-webrtc-pilot"
    try:
        metadata = marker.lstat()
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                or metadata.st_mode & 0o077 or metadata.st_size != 37):
            return None
        return UUID(marker.read_text().strip())
    except (OSError, ValueError):
        return None


def public_pilot_enabled(origin, configured_session, session):
    """Public WebRTC stays off unless the HTTPS IP origin and UUID agree."""
    if origin not in {"https://192.0.2.21:51443", "https://192.0.2.20"} or not configured_session:
        return False
    try:
        return UUID(configured_session) == session
    except (TypeError, ValueError):
        return False


CANDIDATE_SQL = """
    SELECT r.rig, r.gpu FROM browser_rigs r
    WHERE r.available AND r.heartbeat > clock_timestamp()-interval '20 seconds'
      AND (r.boot_passthrough_validated OR NOT EXISTS (
        SELECT FROM gpu_inventory i WHERE i.rig=r.rig AND i.gpu=r.gpu AND i.boot_vga))
      AND NOT EXISTS (SELECT FROM sessions s WHERE s.rig=r.rig
        AND s.state NOT IN ('FAILED', 'COMPLETED'))
"""


def compute_performance_available(conn):
    return conn.execute("""SELECT 1 FROM browser_rigs WHERE performance_enabled AND available
        AND heartbeat>clock_timestamp()-interval '20 seconds' LIMIT 1""").fetchone() is not None


def gpu_available(conn):
    return conn.execute(CANDIDATE_SQL + """ AND r.rig NOT IN ('rig1','rig3','rig4') AND NOT EXISTS (
        SELECT 1 FROM gpu_bookings b WHERE b.rig=r.rig
          AND b.ends_at>now() AND b.starts_at<=now()+interval '10 minutes') LIMIT 1""").fetchone() is not None


def lock_rig_capacity(conn, rig):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("browser-capacity:" + rig,))


def reserve(conn, session, account, *, performance=False, rig=None, gpu=None, booking=None, game=None):
    app_id, build = game if game else (None, None)
    candidate = conn.execute(CANDIDATE_SQL + """
        AND (NOT %(performance)s OR r.performance_enabled)
        AND (%(app_id)s::integer IS NOT NULL OR r.rig NOT IN ('rig1','rig3','rig4'))
        AND (%(rig)s::text IS NULL OR (r.rig=%(rig)s AND r.gpu=%(gpu)s))
        AND (%(app_id)s::integer IS NULL OR EXISTS (
          SELECT 1 FROM game_library_builds g WHERE g.rig=r.rig AND g.app_id=%(app_id)s AND g.build=%(build)s))
        AND (%(booking)s::uuid IS NOT NULL OR NOT EXISTS (
          SELECT 1 FROM gpu_bookings b WHERE b.rig=r.rig
          AND b.ends_at>now() AND b.starts_at <= now()+interval '10 minutes'))
        ORDER BY r.rig,r.gpu FOR UPDATE OF r SKIP LOCKED LIMIT 1""",
        {"performance": performance, "rig": rig, "gpu": gpu, "booking": booking,
         "app_id": app_id, "build": build}).fetchone()
    if not candidate:
        return False
    lock_rig_capacity(conn, candidate["rig"])
    if conn.execute("""SELECT 1 FROM sessions WHERE rig=%s
        AND state NOT IN ('FAILED', 'COMPLETED') LIMIT 1""", (candidate["rig"],)).fetchone():
        return False
    if booking is None and conn.execute("""SELECT 1 FROM gpu_bookings
        WHERE rig=%s AND ends_at>clock_timestamp()
        AND starts_at<=clock_timestamp()+interval '10 minutes' LIMIT 1""",
        (candidate["rig"],)).fetchone():
        return False
    if booking is not None and not conn.execute("""SELECT 1 FROM gpu_bookings
        WHERE id=%s AND account_id=%s AND rig=%s AND gpu=%s
          AND starts_at<=clock_timestamp() AND ends_at>clock_timestamp()""",
        (booking, account, candidate["rig"], candidate["gpu"])).fetchone():
        return False
    conn.execute("""INSERT INTO sessions(id,account_id,rig,gpu,booking_id,state)
        VALUES (%s,%s,%s,%s,%s,'REQUESTED')""",
        (session, account, candidate["rig"], candidate["gpu"], booking))
    conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))
    conn.execute("INSERT INTO events(session_id,state) VALUES (%s,'REQUESTED')", (session,))
    return True


def secure_origin(value):
    origin = urlsplit(value)
    if (origin.scheme != "https" or not origin.hostname or origin.username is not None
            or origin.path or origin.query or origin.fragment):
        raise ValueError("Expected an HTTPS origin without path or credentials")
    return origin


def session_origin(base, session):
    origin = secure_origin(base)
    return f"https://{session}.{origin.netloc}"


def ready(conn, session, account):
    return conn.execute("""
        SELECT s.id FROM sessions s JOIN browser_streams b ON b.session_id=s.id
        WHERE s.id=%s AND s.account_id=%s AND s.state IN ('READY','DISCONNECTED')
        AND (s.disconnect_deadline IS NULL OR s.disconnect_deadline>clock_timestamp())
        AND (SELECT paid_until FROM session_access_deadline WHERE id=s.id) > clock_timestamp()
    """, (session, account)).fetchone()


def reap(conn):
    """Run on the rig controller clock even when there is no dashboard traffic."""
    rows = conn.execute("""
      SELECT s.id, s.state, s.ready_at, s.disconnect_deadline, s.download_hold_until, b.last_seen,
             (SELECT paid_until FROM session_access_deadline WHERE id=s.id) AS paid_until,
             clock_timestamp() AS current
      FROM sessions s JOIN browser_streams b ON b.session_id=s.id
      WHERE s.state IN ('READY','DISCONNECTED')
      FOR UPDATE OF s,b SKIP LOCKED
    """).fetchall()
    from datetime import timedelta
    for row in rows:
        seen = row["last_seen"] or row["ready_at"]
        deadline = row["disconnect_deadline"] or seen + timedelta(minutes=5)
        if row["download_hold_until"]:
            deadline = max(deadline, row["download_hold_until"])
        if min(deadline, row["paid_until"]) <= row["current"]:
            transition(conn, row["id"], "STOPPING", verified_at=min(deadline, row["paid_until"]),
                       reason="Timp consumat sau perioada de reconectare a expirat")
        elif row["state"] == "READY" and seen + timedelta(seconds=20) <= row["current"]:
            transition(conn, row["id"], "DISCONNECTED")
            conn.execute("UPDATE sessions SET disconnect_deadline=%s WHERE id=%s", (deadline, row["id"]))
