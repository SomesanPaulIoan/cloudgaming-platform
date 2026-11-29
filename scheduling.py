"""Persistent allocation for the current one-session-per-rig topology."""
from datetime import timedelta
import os
from pathlib import Path
from uuid import uuid4

from game_vault import PILOT_BUILDS
from lifecycle import settle, transition
from staging_topology import MULTI_VM_DISK_GIB, RIG_SLOTS

PREP = timedelta(minutes=5)
LIVE = "('REQUESTED','ALLOCATING','STOPPING_MINER','PREPARING_GPU','CREATING_VM','BOOTING_VM','PREPARING_STREAM','READY','DISCONNECTED')"
SCHEDULE_LOCK = 1842037126
QUARANTINED_GPUS = tuple((rig, slot.uuid) for rig, slots in RIG_SLOTS.items()
                        for slot in slots.values() if slot.quarantine_reason)

ELIGIBLE = """
    SELECT r.rig,r.gpu,i.model,r.equivalence_group FROM browser_rigs r
    JOIN gpu_inventory i USING (rig,gpu)
    WHERE r.heartbeat>clock_timestamp()-interval '20 seconds'
      AND (to_jsonb(r)->>'maintenance_owner') IS NULL
      AND (r.available OR EXISTS (SELECT 1 FROM sessions s WHERE s.rig=r.rig AND s.gpu=r.gpu
          AND s.state IN ('READY','DISCONNECTED')))
      AND (i.boot_vga IS DISTINCT FROM true OR r.boot_passthrough_validated)
      AND EXISTS (SELECT 1 FROM game_library_builds l
          WHERE l.rig=r.rig AND l.app_id=%(app)s AND l.build=%(build)s)
"""


class Conflict(ValueError):
    pass


def launch_scope_enabled():
    return (Path(__file__).resolve().parent / "runtime/production-fleet-v1").is_file()


def commercial_rig_allowed(rig):
    return ((not launch_scope_enabled() or rig in ("rig1", "rig2", "rig3"))
            and (rig != "rig2" or not rig2_worker_maintenance()))


def rig2_worker_maintenance():
    return (Path(__file__).resolve().parent / "runtime/rig2-worker-maintenance").is_file()


def commercial_rig_sql(alias):
    scope = f"{alias}.rig IN ('rig1','rig2','rig3')" if launch_scope_enabled() else "TRUE"
    if rig2_worker_maintenance():
        return f"({scope} AND {alias}.rig <> 'rig2')"
    return scope


def commercial_gpu_sql(alias):
    """Use the reviewed VFIO quarantine for allocator reads as well."""
    scope = commercial_rig_sql(alias)
    if QUARANTINED_GPUS:
        keys = ", ".join(map(repr, QUARANTINED_GPUS))
        return f"({scope} AND ({alias}.rig, {alias}.gpu) NOT IN ({keys}))"
    return scope


def enabled():
    return os.environ.get("PCG_SCHEDULING_V2") == "1"


def parallel_rigs():
    """Explicit controller allowlist for rigs with a certified multi-VM worker."""
    selected = tuple(filter(None, os.environ.get("PCG_MULTI_VM_RIGS", "").split(",")))
    if set(selected) - RIG_SLOTS.keys() or len(set(selected)) != len(selected):
        raise ValueError("Unknown or duplicate multi-VM rig")
    return selected


def parallel_scope_matches(conn):
    selected = parallel_rigs()
    if not selected:
        return True
    if not conn.execute("SELECT to_regclass('multi_vm_admission_policy') AS policy").fetchone()["policy"]:
        return False
    row = conn.execute("SELECT rigs FROM multi_vm_admission_policy WHERE singleton").fetchone()
    return bool(row and set(row["rigs"]) == set(selected))


def parallel_gpu(rig, gpu):
    return gpu if rig in parallel_rigs() else None


def replacement_capacity(source, target):
    """The reviewed Ubuntu fleet shares the 8 vCPU and 16 GiB profile."""
    if source == target:
        return True
    if source not in MULTI_VM_DISK_GIB and target not in MULTI_VM_DISK_GIB:
        return True  # Existing equivalence groups outside the Ubuntu fleet.
    active = parallel_rigs()
    return (source in active and target in active
            and MULTI_VM_DISK_GIB[target] >= MULTI_VM_DISK_GIB[source])


def replacement_build(conn, source, target, app):
    if source == target or source not in MULTI_VM_DISK_GIB:
        return True
    build = PILOT_BUILDS.get(app)
    if build is None:
        return False
    return conn.execute("""SELECT 1 FROM game_library_builds a
        JOIN game_library_builds b USING (app_id,build,sha256)
        WHERE a.rig=%s AND b.rig=%s AND a.app_id=%s AND a.build=%s
          AND a.state='INSTALLED' AND b.state='INSTALLED'""",
        (source, target, app, build)).fetchone() is not None


def lock(conn):
    # Book, reserve, advance an automatic booking, and extend share this short
    # transaction-wide mutex. Hardware execution happens after commit.
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEDULE_LOCK,))


def pearl_restart_allowed(conn, rig, gpu):
    if (rig, gpu) in QUARANTINED_GPUS:
        return False
    lock(conn)
    if not parallel_scope_matches(conn):
        return False
    return not conn.execute("""SELECT 1 FROM browser_rigs r
        WHERE rig=%s AND gpu=%s AND (to_jsonb(r)->>'maintenance_owner') IS NOT NULL
        UNION ALL SELECT 1 FROM gpu_bookings
        WHERE rig=%s AND gpu=%s AND released_at IS NULL
          AND ends_at>clock_timestamp()
          AND starts_at<=clock_timestamp()+interval '15 minutes' LIMIT 1""",
        (rig, gpu, rig, gpu)).fetchone()


def duration(value, minimum=1800, *, all_time=False):
    if all_time:
        if type(value) is not int or not 0 < value < 14400:
            raise ValueError("Alege un sold rămas mai mic de 4 ore.")
        return value
    if type(value) is not int or not minimum <= value <= 14400 or value % 1800:
        raise ValueError("Alege o durată în pași de 30 de minute.")
    return value


def now(conn):
    return conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]


def balance(conn, account):
    return conn.execute("SELECT coalesce(sum(delta),0) AS seconds FROM ledger WHERE account_id=%s",
                        (account,)).fetchone()["seconds"]


GPU_MODELS = ("RTX 4080", "RTX 4090", "RTX 5080")


def gpu_family(model):
    name = model.removeprefix("NVIDIA GeForce ")
    return "RTX 4080" if name == "RTX 4080 SUPER" else name


def eligible(conn, app, *, rig=None, gpu=None):
    build = PILOT_BUILDS.get(app)
    if not build:
        return []
    return conn.execute(ELIGIBLE + f"""
        AND {commercial_gpu_sql("r")}
        AND (%(rig)s::text IS NULL OR r.rig=%(rig)s)
        AND (%(gpu)s::text IS NULL OR r.gpu=%(gpu)s)
        ORDER BY r.rig,r.gpu""", {"app": app, "build": build, "rig": rig, "gpu": gpu}).fetchall()


def booking_conflicts(conn, account, rig, start, end, *, gpu=None, exclude=None):
    return conn.execute("""
        SELECT id,account_id,rig,gpu,game_app_id,flexible,starts_at,ends_at
        FROM gpu_bookings WHERE released_at IS NULL
          AND (%(exclude)s::uuid IS NULL OR id<>%(exclude)s)
          AND ((rig=%(rig)s AND (%(gpu)s::text IS NULL OR gpu=%(gpu)s) AND starts_at < %(end)s+%(prep)s AND ends_at > %(start)s-%(prep)s)
            OR (account_id=%(account)s AND starts_at < %(end)s AND ends_at > %(start)s))
        ORDER BY starts_at,id""",
        {"account": account, "rig": rig, "start": start, "end": end,
         "prep": PREP, "gpu": parallel_gpu(rig, gpu), "exclude": exclude}).fetchall()


def live_conflict(conn, account, rig, start, end, *, gpu=None, exclude=None):
    return conn.execute(f"""
        SELECT 1 FROM sessions s JOIN session_access_deadline d ON d.id=s.id
        WHERE s.state IN {LIVE} AND ((s.rig=%(rig)s AND (%(gpu)s::text IS NULL OR s.gpu IS NULL OR s.gpu=%(gpu)s)) OR s.account_id=%(account)s)
          AND (%(exclude)s::uuid IS NULL OR s.id<>%(exclude)s)
          AND s.requested_at < %(end)s
          AND coalesce(s.protected_until,d.paid_until,'infinity'::timestamptz)
              > %(start)s - CASE WHEN s.rig=%(rig)s AND (%(gpu)s::text IS NULL OR s.gpu IS NULL OR s.gpu=%(gpu)s) THEN %(prep)s ELSE interval '0' END
        LIMIT 1""", {"account": account, "rig": rig, "start": start, "end": end,
                    "prep": PREP, "gpu": parallel_gpu(rig, gpu), "exclude": exclude}).fetchone() is not None


def booking_options(conn, account, app, start, end):
    return [item for item in eligible(conn, app)
            if not booking_conflicts(conn, account, item["rig"], start, end, gpu=item["gpu"])
            and not live_conflict(conn, account, item["rig"], start, end, gpu=item["gpu"])]


def session_slot_free(conn, account, rig, gpu):
    return not conn.execute("""SELECT 1 FROM sessions
        WHERE ((rig=%s AND (%s::text IS NULL OR gpu IS NULL OR gpu=%s)) OR account_id=%s)
          AND state NOT IN ('COMPLETED','FAILED') LIMIT 1""",
        (rig, gpu, gpu, account)).fetchone()


def booking_balance(conn, account, wallet=None):
    held = conn.execute("""SELECT coalesce(max(coalesce(extract(epoch FROM protected_until-ready_at),
                      planned_seconds)),0) AS seconds FROM sessions
        WHERE account_id=%s AND booking_id IS NULL AND state NOT IN ('COMPLETED','FAILED')""",
        (account,)).fetchone()["seconds"]
    return int(max(0, (balance(conn, account) if wallet is None else wallet) - held))


def walk_in_options(conn, account, app, *, current=None, allowance=None, exact=False):
    current = current or now(conn)
    wallet = balance(conn, account) if allowance is None else allowance
    result = []
    for item in eligible(conn, app):
        rig = item["rig"]
        gpu = parallel_gpu(rig, item["gpu"])
        if not session_slot_free(conn, account, rig, gpu):
            continue
        booking = conn.execute("""SELECT min(starts_at) AS next FROM gpu_bookings
            WHERE released_at IS NULL AND ends_at>%s
              AND ((rig=%s AND (%s::text IS NULL OR gpu=%s)) OR account_id=%s)""",
            (current, rig, gpu, gpu, account)).fetchone()["next"]
        max_seconds = min(wallet, 14400)
        if booking:
            # One shared turnover window before the next reservation. The
            # current session's startup allowance is separately unbilled.
            max_seconds = min(max_seconds, int((booking - PREP - current - PREP).total_seconds()))
        item = dict(item, max_seconds=int(max(0, max_seconds)), max_minutes=max(0, max_seconds // 1800 * 30),
                    available_until=booking - PREP if booking else None,
                    next_booking=booking)
        item.pop("equivalence_group")
        if item["max_seconds"] >= (1 if exact else 1800):
            result.append(item)
    return result


def event(conn, booking, kind, detail=None):
    conn.execute("INSERT INTO booking_events(booking_id,event,detail) VALUES (%s,%s,%s)",
                 (booking, kind, detail))


def retry_on_equivalent(conn, rig, gpu, current):
    target = conn.execute("""SELECT r.equivalence_group,i.model FROM browser_rigs r
        JOIN gpu_inventory i USING(rig,gpu) WHERE r.rig=%s AND r.gpu=%s""",
        (rig,gpu)).fetchone()
    if not target or not target["equivalence_group"]:
        return None
    candidates = conn.execute("""SELECT b.* FROM gpu_bookings b
        JOIN browser_rigs r USING(rig,gpu) JOIN gpu_inventory i USING(rig,gpu)
        WHERE b.rig<>%s AND b.game_app_id IS NOT NULL AND b.flexible AND b.released_at IS NULL
          AND r.equivalence_group=%s AND i.model=%s AND b.starts_at<=%s AND b.ends_at>%s
          AND (SELECT count(*) FROM sessions s WHERE s.booking_id=b.id)=1
          AND EXISTS (SELECT 1 FROM sessions s WHERE s.booking_id=b.id
              AND s.state='FAILED' AND s.ready_at IS NULL AND s.ended_at IS NOT NULL)
        ORDER BY b.starts_at,b.id LIMIT 10""",
        (rig,target["equivalence_group"],target["model"],current+PREP,current+PREP)).fetchall()
    for booking in candidates:
        if (not replacement_capacity(booking["rig"], rig)
                or not replacement_build(conn, booking["rig"], rig, booking["game_app_id"])):
            continue
        if not eligible(conn,booking["game_app_id"],rig=rig,gpu=gpu):
            continue
        if booking_conflicts(conn,booking["account_id"],rig,booking["starts_at"],booking["ends_at"],
                             gpu=gpu, exclude=booking["id"]):
            continue
        if live_conflict(conn,booking["account_id"],rig,booking["starts_at"],booking["ends_at"],gpu=gpu):
            continue
        return booking
    return None


def prepare_due(conn, rig, gpu):
    """Called by the trusted worker when it has already observed an idle GPU."""
    lock(conn)
    current = now(conn)
    booking = conn.execute("""SELECT * FROM gpu_bookings b
        WHERE b.rig=%s AND b.gpu=%s AND b.game_app_id IS NOT NULL AND b.released_at IS NULL
          AND b.starts_at<=%s AND b.ends_at>%s
          AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.booking_id=b.id AND s.ready_at IS NOT NULL)
          AND (SELECT count(*) FROM sessions s WHERE s.booking_id=b.id)<2
        ORDER BY b.starts_at LIMIT 1""", (rig, gpu, current + PREP, current)).fetchone()
    if booking is None:
        booking = retry_on_equivalent(conn,rig,gpu,current)
    if not booking or not eligible(conn, booking["game_app_id"], rig=rig, gpu=gpu):
        return
    account = booking["account_id"]
    conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))
    if not session_slot_free(conn, account, rig, parallel_gpu(rig, gpu)):
        return
    if (booking["rig"],booking["gpu"]) != (rig,gpu):
        conn.execute("UPDATE gpu_bookings SET rig=%s,gpu=%s WHERE id=%s",(rig,gpu,booking["id"]))
        event(conn,booking["id"],"REALLOCATED","Relansare după curățare confirmată")
    session = uuid4()
    conn.execute("""INSERT INTO sessions(id,account_id,rig,gpu,booking_id,state,game_app_id,protected_until)
        VALUES (%s,%s,%s,%s,%s,'REQUESTED',%s,%s)""",
        (session, account, rig, gpu, booking["id"], booking["game_app_id"], booking["ends_at"]))
    conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))
    conn.execute("INSERT INTO events(session_id,state) VALUES (%s,'REQUESTED')", (session,))
    event(conn, booking["id"], "PREPARING")


def expire_unclaimed(conn):
    """Release expired requests only if hardware ownership was never claimed."""
    pending = conn.execute("""SELECT id,account_id FROM sessions WHERE state='REQUESTED'
        AND protected_until IS NOT NULL AND requested_at<clock_timestamp()-interval '5 minutes'
        ORDER BY requested_at LIMIT 10""").fetchall()
    for candidate in pending:
        locked = conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE SKIP LOCKED",
                              (candidate["account_id"],)).fetchone()
        if not locked:
            continue
        row = conn.execute("""SELECT id,booking_id FROM sessions WHERE id=%s AND state='REQUESTED'
            FOR UPDATE SKIP LOCKED""", (candidate["id"],)).fetchone()
        if not row:
            continue
        transition(conn,row["id"],"STOPPING",reason="Workerul nu a preluat solicitarea")
        transition(conn,row["id"],"CLEANING")
        settle(conn,row["id"],"FAILED",cleanup_confirmed=True)
        if row["booking_id"]:
            event(conn,row["booking_id"],"FAILED","Solicitare nerevendicată")


def relocate_future(conn, conflict, current):
    if (not conflict["flexible"] or not conflict["game_app_id"]
            or conflict["starts_at"] <= current + PREP):
        return False
    if conn.execute("SELECT 1 FROM sessions WHERE booking_id=%s", (conflict["id"],)).fetchone():
        return False
    source = conn.execute("""SELECT i.model,r.rig,r.equivalence_group FROM gpu_inventory i
        JOIN browser_rigs r USING (rig,gpu) WHERE i.rig=%s AND i.gpu=%s""",
        (conflict["rig"], conflict["gpu"])).fetchone()
    if not source or not source["equivalence_group"]:
        return False
    for target in eligible(conn, conflict["game_app_id"]):
        if ((target["rig"] == source["rig"]
             and (target["gpu"] == conflict["gpu"] or not parallel_gpu(target["rig"], target["gpu"])))
                or target["model"] != source["model"]
                or target["equivalence_group"] != source["equivalence_group"]
                or not replacement_capacity(source["rig"], target["rig"])):
            continue
        if not replacement_build(conn, source["rig"], target["rig"], conflict["game_app_id"]):
            continue
        if booking_conflicts(conn, conflict["account_id"], target["rig"], conflict["starts_at"],
                             conflict["ends_at"], gpu=target["gpu"], exclude=conflict["id"]):
            continue
        if live_conflict(conn, conflict["account_id"], target["rig"], conflict["starts_at"], conflict["ends_at"], gpu=target["gpu"]):
            continue
        conn.execute("UPDATE gpu_bookings SET rig=%s,gpu=%s WHERE id=%s",
                     (target["rig"], target["gpu"], conflict["id"]))
        event(conn, conflict["id"], "REALLOCATED")
        return True
    return False


def extend(conn, account, session_id, request_id, seconds):
    lock(conn)
    conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (account,))
    session = conn.execute("SELECT * FROM sessions WHERE id=%s AND account_id=%s FOR UPDATE",
                           (session_id, account)).fetchone()
    if not session:
        raise LookupError("Sesiunea nu există.")
    previous = conn.execute("SELECT seconds,ends_at FROM session_extensions WHERE session_id=%s AND request_id=%s",
                            (session_id, request_id)).fetchone()
    if previous:
        if previous["seconds"] != seconds:
            raise Conflict("Identificatorul a fost folosit cu altă durată.")
        return previous["ends_at"]
    current = now(conn)
    if session["state"] not in {"READY", "DISCONNECTED"} or not session["protected_until"]:
        raise Conflict("Sesiunea nu mai poate fi prelungită.")
    access = conn.execute("SELECT paid_until,wallet_until FROM session_access_deadline WHERE id=%s", (session_id,)).fetchone()
    if not access["paid_until"] or access["paid_until"] <= current:
        raise Conflict("Sesiunea a expirat.")
    previous_end = session["protected_until"]
    end = previous_end + timedelta(seconds=seconds)
    prepaid = session["booking_id"]
    if session.get("qa_entitlement_account"):
        entitlement = conn.execute("""SELECT expires_at FROM qa_session_entitlements
            WHERE account_id=%s AND disabled_at IS NULL FOR UPDATE""", (account,)).fetchone()
        limit = session["ready_at"] + timedelta(hours=1)
        if not entitlement or end > min(limit, entitlement["expires_at"]):
            raise Conflict("Prelungirea depășește dreptul QA.")
    elif (prepaid and balance(conn, account) < seconds) or (not prepaid and access["wallet_until"] < end):
        raise Conflict("Sold insuficient. Adaugă timp în cont înainte să încerci din nou.")
    conflicts = booking_conflicts(conn, account, session["rig"], previous_end, end, gpu=session["gpu"], exclude=prepaid)
    for conflict in conflicts:
        if conflict["account_id"] == account or not relocate_future(conn, conflict, current):
            raise Conflict("O rezervare confirmată limitează prelungirea pe această configurație.")
    if prepaid:
        conn.execute("UPDATE gpu_bookings SET ends_at=%s WHERE id=%s", (end, prepaid))
        memo = "Prelungire interval rezervat"
        conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
            VALUES (%s,%s,'ADJUSTMENT',%s,%s)""", (account, -seconds, memo, request_id))
        event(conn, prepaid, "EXTENDED")
    conn.execute("UPDATE sessions SET protected_until=%s WHERE id=%s", (end, session_id))
    conn.execute("INSERT INTO session_extensions VALUES (%s,%s,%s,%s)", (session_id, request_id, seconds, end))
    conn.execute("INSERT INTO events(session_id,state,detail) VALUES (%s,'EXTENDED',%s)",
                 (session_id, "Interval extins"))
    return end
