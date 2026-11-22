"""Restricted command vocabulary for the root pilot runner's database subprocess."""
import json
import os
from pathlib import Path
import sys
from uuid import UUID

from app import db
from browser_rig import advance, announce, claim, finish
from browser_sessions import reap
from lifecycle import transition
from game_vault import APP_ID, MAX_UPLOAD, PILOT_ACCOUNT, PILOT_BUILDS, commit, latest, load

RIG = "rig2"
RIG2_HARDWARE = json.loads(Path(__file__).with_name("rig2-hardware.json").read_text())


def perform(conn, action, args, *, slot="c1"):
    gpu = RIG2_HARDWARE[slot]["uuid"]
    return perform_on_device(conn, RIG, gpu, action, args)


def perform_on_device(conn, rig, gpu, action, args, *, snapshot=None):
    """Scope controller operations to the rig and GPU authenticated by its caller."""
    if action == "advertise" and args in (["on"], ["off"], ["on", "performance"], ["off", "performance"]):
        return announce(conn, rig, gpu, available=args[0] == "on", performance_enabled=len(args) == 2)
    if action == "claim" and not args:
        row = claim(conn, rig, gpu)
        if row and row["booking_id"] and conn.execute(
                "SELECT 1 FROM gpu_bookings WHERE id=%s AND ends_at<=clock_timestamp()",
                (row["booking_id"],)).fetchone():
            transition(conn, row["id"], "STOPPING", reason="Intervalul rezervat a expirat înainte de pornire")
            transition(conn, row["id"], "CLEANING")
            finish(conn, rig, gpu, row["id"], "FAILED", cleanup_confirmed=True)
            return None
        return row
    if action == "reap" and not args:
        return reap(conn)
    if action == "recover-idle" and not args:
        rows = conn.execute("""SELECT s.id,s.state,b.last_seen FROM sessions s
            JOIN browser_streams b ON b.session_id=s.id
            WHERE s.rig=%s AND s.gpu=%s AND s.state NOT IN ('REQUESTED','COMPLETED','FAILED')
            ORDER BY s.requested_at""", (rig, gpu)).fetchall()
        for abandoned in rows:
            session = abandoned["id"]
            if abandoned["state"] not in {"STOPPING", "CLEANING"}:
                transition(conn, session, "STOPPING", reason="Worker recuperat după întrerupere",
                           verified_at=abandoned["last_seen"])
            transition(conn, session, "CLEANING")
            finish(conn, rig, gpu, session, "FAILED", cleanup_confirmed=True)
        return len(rows)
    if not args:
        raise ValueError("Missing session")
    session = UUID(args[0])
    row = conn.execute("SELECT s.state,s.account_id,s.compute_profile,s.game_app_id,a.username FROM sessions s JOIN accounts a ON a.id=s.account_id WHERE s.id=%s AND s.rig=%s AND s.gpu=%s",
                       (session, rig, gpu)).fetchone()
    if not row:
        raise LookupError("Session is outside the pilot")
    if action == "machine" and len(args) == 1:
        expired = conn.execute("""SELECT 1 FROM sessions s JOIN gpu_bookings b ON b.id=s.booking_id
            WHERE s.id=%s AND b.ends_at<=clock_timestamp()""", (session,)).fetchone()
        machine = {"account_id": row["account_id"], "compute_profile": row["compute_profile"]}
        if row["game_app_id"] is not None:
            app_id = row["game_app_id"]
            build = PILOT_BUILDS.get(app_id)
            if not build or row["username"] != PILOT_ACCOUNT:
                raise ValueError("Unsupported game pilot")
            if not conn.execute("SELECT 1 FROM game_library_builds WHERE rig=%s AND app_id=%s AND build=%s",
                                (rig, app_id, build)).fetchone():
                raise LookupError("Game build missing from the local inventory")
            machine.update(game_app_id=app_id, game_build=build)
        if expired:
            machine["expired_booking"] = True
        return machine
    if action == "restore-seed" and len(args) == 1:
        if row["state"] != "ALLOCATING" or row["game_app_id"] != APP_ID or row["username"] != PILOT_ACCOUNT:
            raise ValueError("Restore is limited to the owner's Enhanced session before boot")
        version = latest(conn, row["account_id"])
        return {"version": version["id"], "files": load(conn, row["account_id"], version["id"])} if version else None
    if action == "commit-save" and len(args) == 2:
        if rig not in {RIG, "rig1", "rig3", "rig4"} or row["state"] not in {"READY", "DISCONNECTED", "STOPPING"} or row["game_app_id"] != APP_ID or row["username"] != PILOT_ACCOUNT:
            raise ValueError("Save commit is limited to the pilot owner during a usable session or shutdown")
        parent = UUID(args[1]) if args[1] else None
        if snapshot is None:
            raw = sys.stdin.buffer.read(MAX_UPLOAD + 1)
            if len(raw) > MAX_UPLOAD:
                raise ValueError("Save snapshot exceeds the Vault limit")
            snapshot = json.loads(raw)
        files = snapshot
        if not isinstance(files, dict):
            raise ValueError("Invalid save snapshot")
        if not files:
            return {"status": "EMPTY"}
        account = row["account_id"]
        if parent:
            previous = load(conn, account, parent)
            files = {**previous, **files}
            if previous == files:
                return {"status": "UNCHANGED"}
        receipt = commit(conn, account, files, build=PILOT_BUILDS[APP_ID], rig=rig,
                         parent=parent, session=session)
        if load(conn, account, receipt["id"]) != files:
            raise OSError("Vault read-back did not match")
        return receipt
    if action == "startup-failure" and len(args) == 2:
        phase = args[1]
        if phase not in {"seed", "mount-game-library", "install-selkies-local", "wait-for-package-network", "package-index",
                         "install-selkies", "configure-desktop", "wait-for-stream", "boot-timeout",
                         "video-probe", "restore-save"}:
            raise ValueError("Unknown startup phase")
        conn.execute("INSERT INTO events(session_id,state,detail) VALUES (%s,'STARTUP_FAILURE',%s)",
                     (session, phase))
        return None
    if action == "guest-disk" and len(args) == 2 and args[1].isdecimal():
        free = int(args[1])
        if not 0 <= free <= 400_000_000_000:
            raise ValueError("Unexpected guest disk space")
        conn.execute("""UPDATE browser_streams SET guest_disk_available=%s,guest_disk_checked_at=now()
                        WHERE session_id=%s""", (free, session))
        return None
    if action == "state" and len(args) == 1:
        return row["state"]
    if action == "webrtc-ready" and len(args) == 1 and rig in {RIG, "rig1", "rig3", "rig4"}:
        return advance(conn, rig, gpu, session, "READY", stream_ready=True, transport="webrtc")
    if action == "advance" and len(args) == 2:
        return advance(conn, rig, gpu, session, args[1], stream_ready=args[1] == "READY")
    if action == "finalize" and len(args) == 2 and args[1] in {"FAILED", "COMPLETED"}:
        if row["state"] not in {"STOPPING", "CLEANING"}:
            transition(conn, session, "STOPPING", reason="Pilot încheiat")
        transition(conn, session, "CLEANING")
        return finish(conn, rig, gpu, session, args[1], cleanup_confirmed=True)
    if action == "stop" and len(args) == 1:
        if row["state"] not in {"STOPPING", "CLEANING", "COMPLETED", "FAILED"}:
            seen = conn.execute("SELECT last_seen FROM browser_streams WHERE session_id=%s",
                                (session,)).fetchone()
            return transition(conn, session, "STOPPING", reason="Pilot oprit sau indisponibil",
                              verified_at=seen["last_seen"] if seen else None)
        return None
    raise ValueError("Unknown worker operation")


if __name__ == "__main__":
    with db() as connection:
        print(json.dumps(perform(connection, sys.argv[1], sys.argv[2:], slot=os.environ.get("PCG_WORKER_GPU_SLOT", "c1")), default=str))
