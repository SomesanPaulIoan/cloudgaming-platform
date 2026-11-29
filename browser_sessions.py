"""Browser admission and presence on the existing PostgreSQL lifecycle."""
from datetime import timedelta
import hashlib
import os
from pathlib import Path
import stat
from urllib.parse import urlsplit
from uuid import UUID

from psycopg.types.json import Jsonb

from lifecycle import reconnect_grace, transition
import scheduling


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
    if origin not in {"https://86.125.131.3:51443", "https://31.97.46.227"} or not configured_session:
        return False
    try:
        return UUID(configured_session) == session
    except (TypeError, ValueError):
        return False


def same_rig_scope(alias, candidate="r"):
    # Rig names come solely from scheduling.parallel_rigs' fixed allowlist.
    rigs = scheduling.parallel_rigs()
    if not rigs:
        return f"{alias}.rig={candidate}.rig"
    allowed = ", ".join(repr(rig) for rig in rigs)
    return (f"{alias}.rig={candidate}.rig AND "
            f"({candidate}.rig NOT IN ({allowed}) OR {alias}.gpu IS NULL OR {alias}.gpu={candidate}.gpu)")


def candidate_sql():
    return f"""
        SELECT r.rig, r.gpu FROM browser_rigs r
        WHERE {scheduling.commercial_gpu_sql('r')}
          AND r.available AND r.heartbeat > clock_timestamp()-interval '20 seconds'
          AND (to_jsonb(r)->>'maintenance_owner') IS NULL
          AND (r.boot_passthrough_validated OR NOT EXISTS (
            SELECT FROM gpu_inventory i WHERE i.rig=r.rig AND i.gpu=r.gpu AND i.boot_vga))
          AND NOT EXISTS (SELECT FROM sessions s WHERE {same_rig_scope("s")}
            AND s.state NOT IN ('FAILED', 'COMPLETED'))
    """


def walk_in_window_sql():
    released = "AND b.released_at IS NULL" if scheduling.enabled() else ""
    lead = "40 minutes" if scheduling.enabled() else "10 minutes"
    return f"""NOT EXISTS (
        SELECT 1 FROM gpu_bookings b WHERE {same_rig_scope("b")} {released}
          AND b.ends_at>clock_timestamp()
          AND b.starts_at<=clock_timestamp()+interval '{lead}')"""


CATALOG_BUILD_SQL = """EXISTS (
    SELECT 1 FROM game_library_builds g WHERE g.rig=r.rig
      AND %(builds)s::jsonb ->> g.app_id::text = g.build)"""


def catalog_walk_in_available(conn, builds):
    return conn.execute(candidate_sql() + " AND " + walk_in_window_sql() + " AND "
                        + CATALOG_BUILD_SQL + " LIMIT 1",
                        {"builds": Jsonb(builds)}).fetchone() is not None


def catalog_capacity(conn, builds):
    """Separate fleet inventory from fresh workers and walk-in eligibility."""
    return conn.execute(f"""
        WITH walk_in AS ({candidate_sql()} AND {walk_in_window_sql()} AND {CATALOG_BUILD_SQL})
        SELECT count(*) AS inventory,
               count(*) FILTER (WHERE r.heartbeat>clock_timestamp()-interval '20 seconds') AS online,
               count(*) FILTER (WHERE r.rig IS NOT NULL AND {CATALOG_BUILD_SQL}
                   AND {scheduling.commercial_gpu_sql('i')}
                   AND (to_jsonb(r)->>'maintenance_owner') IS NULL
                   AND (i.boot_vga IS DISTINCT FROM true OR r.boot_passthrough_validated)) AS allocated,
               count(*) FILTER (WHERE w.rig IS NOT NULL) AS available,
               count(DISTINCT w.rig) AS available_rigs
        FROM gpu_inventory i LEFT JOIN browser_rigs r USING (rig,gpu)
        LEFT JOIN walk_in w USING (rig,gpu)
        WHERE {scheduling.commercial_rig_sql('i')}
    """, {"builds": Jsonb(builds)}).fetchone()


def compute_performance_available(conn):
    return conn.execute(f"""SELECT 1 FROM browser_rigs r WHERE performance_enabled AND available
        AND {scheduling.commercial_gpu_sql('r')} AND (to_jsonb(r)->>'maintenance_owner') IS NULL
        AND heartbeat>clock_timestamp()-interval '20 seconds' LIMIT 1""").fetchone() is not None


def gpu_available(conn):
    if "rig2" in scheduling.parallel_rigs():
        return False
    return conn.execute(candidate_sql() + " AND r.rig NOT IN ('rig1','rig3','rig4') AND "
                        + walk_in_window_sql() + " LIMIT 1").fetchone() is not None

def lock_rig_capacity(conn, rig):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("browser-capacity:" + rig,))


def qa_health_predicate(qa):
    if not qa or os.environ.get("PCG_QA_FLEET_HEALTH") != "1":
        return ""
    return """
        AND EXISTS (SELECT 1 FROM qa_fleet_health h WHERE h.rig=r.rig AND h.device='host'
                    AND h.state='HEALTHY' AND h.valid_until>clock_timestamp())
        AND EXISTS (SELECT 1 FROM qa_fleet_health h WHERE h.rig=r.rig AND h.device=r.gpu
                    AND h.state='HEALTHY' AND h.valid_until>clock_timestamp())
    """


def reserve(conn, session, account, *, performance=False, rig=None, gpu=None, booking=None, game=None,
            protected=False, qa=False):
    app_id, build = game if game else (None, None)
    candidate = conn.execute(candidate_sql() + qa_health_predicate(qa) + f"""
        AND (NOT %(performance)s OR r.performance_enabled)
        AND (%(app_id)s::integer IS NOT NULL OR (r.rig NOT IN ('rig1','rig3','rig4') AND (r.rig <> 'rig2' OR NOT %(rig2_parallel)s)))
        AND (%(rig)s::text IS NULL OR (r.rig=%(rig)s AND r.gpu=%(gpu)s))
        AND (%(app_id)s::integer IS NULL OR EXISTS (
          SELECT 1 FROM game_library_builds g WHERE g.rig=r.rig AND g.app_id=%(app_id)s AND g.build=%(build)s))
        AND (%(booking)s::uuid IS NOT NULL OR %(protected)s OR {walk_in_window_sql()})
        ORDER BY r.rig,r.gpu FOR UPDATE OF r SKIP LOCKED LIMIT 1""",
        {"performance": performance, "rig2_parallel": "rig2" in scheduling.parallel_rigs(), "rig": rig, "gpu": gpu, "booking": booking,
         "app_id": app_id, "build": build, "protected": protected}).fetchone()
    if not candidate:
        return False
    lock_rig_capacity(conn, candidate["rig"])
    if not scheduling.session_slot_free(conn, account, candidate["rig"],
                                        scheduling.parallel_gpu(candidate["rig"], candidate["gpu"])):
        return False
    if booking is None and not protected and conn.execute(
        "SELECT 1 FROM browser_rigs r WHERE r.rig=%s AND r.gpu=%s AND NOT (" + walk_in_window_sql() + ")",
        (candidate["rig"],candidate["gpu"]),
    ).fetchone():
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
        AND NOT EXISTS (SELECT 1 FROM gpu_bookings booked WHERE booked.id=s.booking_id
                        AND booked.starts_at>clock_timestamp())
        AND (s.disconnect_deadline IS NULL OR s.disconnect_deadline>clock_timestamp())
        AND (SELECT paid_until FROM session_access_deadline WHERE id=s.id) > clock_timestamp()
    """, (session, account)).fetchone()


def reap(conn):
    """Run on the rig controller clock even when there is no dashboard traffic."""
    if scheduling.enabled():
        scheduling.expire_unclaimed(conn)
    rows = conn.execute("""
      SELECT s.id, s.state, s.ready_at, s.disconnect_deadline, s.download_hold_until, b.last_seen,
             booked.starts_at AS access_from,
             (SELECT paid_until FROM session_access_deadline WHERE id=s.id) AS paid_until,
             clock_timestamp() AS current
      FROM sessions s JOIN browser_streams b ON b.session_id=s.id
      LEFT JOIN gpu_bookings booked ON booked.id=s.booking_id
      WHERE s.state IN ('READY','DISCONNECTED')
      FOR UPDATE OF s,b SKIP LOCKED
    """).fetchall()
    for row in rows:
        seen = row["last_seen"] or row["ready_at"]
        if row["access_from"]:
            if row["access_from"] > row["current"]:
                continue
            seen = max(seen, row["access_from"])
        deadline = row["disconnect_deadline"] or seen + reconnect_grace()
        if row["download_hold_until"]:
            deadline = max(deadline, row["download_hold_until"])
        if min(deadline, row["paid_until"]) <= row["current"]:
            transition(conn, row["id"], "STOPPING", verified_at=min(deadline, row["paid_until"]),
                       reason="Timp consumat sau perioada de reconectare a expirat")
        elif row["state"] == "READY" and seen + timedelta(seconds=20) <= row["current"]:
            transition(conn, row["id"], "DISCONNECTED")
            conn.execute("UPDATE sessions SET disconnect_deadline=%s WHERE id=%s", (deadline, row["id"]))
