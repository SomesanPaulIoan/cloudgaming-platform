"""Bridge the approved one-shot Rig 3 pilot into the existing session lifecycle."""
import argparse
import asyncio
import os
from pathlib import Path
import re
import shlex
import stat
import sys
from uuid import UUID

from aiohttp import ClientSession, ClientTimeout, UnixConnector
import psycopg
from psycopg.rows import dict_row

from browser_rig import advance
from browser_sessions import lock_rig_capacity
from game_vault import PILOT_BUILDS
from lifecycle import settle, transition
from stream_relay import serve

RIG = "rig3"
GPU_SLOTS = {
    "01": "GPU-15f5fa6c-2058-17c3-89f8-dc2075380927",
    "41": "GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d",
    "42": "GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f",
    "81": "GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03",
    "c1": "GPU-8939991c-0fdf-e964-83bb-0350e4382890",
}
REMOTE = "paul-ioan-somesan-rig-ai-3"
DSN = f"dbname=postgres host={Path.cwd()}/runtime/socket port=55432"
PHASES = ("ALLOCATING", "STOPPING_MINER", "PREPARING_GPU", "CREATING_VM",
          "BOOTING_VM", "PREPARING_STREAM")


def open_db():
    return psycopg.connect(DSN, row_factory=dict_row, connect_timeout=3)


def reserve(session, username, slot="c1", game_app_id=None):
    with open_db() as conn:
        lock_rig_capacity(conn, RIG)
        account = conn.execute("SELECT id FROM accounts WHERE username=%s FOR UPDATE", (username,)).fetchone()
        if not account:
            raise RuntimeError("Operator account unavailable")
        owner = account["id"]
        if conn.execute("""SELECT 1 FROM sessions WHERE (account_id=%s OR rig=%s)
                          AND state NOT IN ('COMPLETED','FAILED')""", (owner, RIG)).fetchone():
            raise RuntimeError("An existing session conflicts with the pilot")
        if conn.execute("""SELECT 1 FROM gpu_bookings WHERE rig=%s
                         AND starts_at < now() + interval '25 minutes' AND ends_at > now()""",
                        (RIG,)).fetchone():
            raise RuntimeError("Rig 3 has a conflicting reservation")
        remaining = conn.execute("SELECT coalesce(sum(delta),0) AS seconds FROM ledger WHERE account_id=%s",
                                 (owner,)).fetchone()["seconds"]
        if remaining <= 0:
            raise RuntimeError("The operator account has no time balance")
        if game_app_id is not None and not conn.execute(
            "SELECT 1 FROM game_library_builds WHERE rig=%s AND app_id=%s AND build=%s",
            (RIG, game_app_id, PILOT_BUILDS[game_app_id]),
        ).fetchone():
            raise RuntimeError("Selected game is missing from the Rig 3 library")
        conn.execute("""INSERT INTO sessions(id,account_id,rig,gpu,state,game_app_id)
                        VALUES (%s,%s,%s,%s,'REQUESTED',%s)""",
                     (session, owner, RIG, GPU_SLOTS[slot], game_app_id))
        conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))
        conn.execute("INSERT INTO events(session_id,state,detail) VALUES (%s,'REQUESTED','Pilot privat WebRTC')",
                     (session,))
        transition(conn, session, "ALLOCATING")


async def run(session, stage, operator, *, hostinger=False, slot="c1"):
    if slot != "c1" and not hostinger:
        raise ValueError("Only the public media pilot supports non-default slots")
    dashboard = ("https://31.97.46.227" if hostinger
                 else "https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net")
    remote_mode = "--webrtc-internet-probe" if hostinger else "--webrtc-mac-probe"
    if hostinger and os.environ.get("PCG_PUBLIC_WEBRTC_PILOT") != str(session):
        raise RuntimeError("Expected the explicit Hostinger pilot UUID")
    if not re.fullmatch(rf"/home/{REMOTE}/pcg-golden-staging\.[A-Za-z0-9]{{8}}", stage):
        raise ValueError("Invalid Rig 3 staging path")
    folder = Path(f"/run/user/{os.getuid()}/pcg-browser")
    meta = folder.lstat()
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid() or meta.st_mode & 0o077:
        raise RuntimeError("Private stream directory required")
    known_hosts = Path.home() / ".ssh/known_hosts"
    ssh = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
           "-o", "IdentitiesOnly=yes", "-o", f"UserKnownHostsFile={known_hosts}",
           "-i", str(Path.home() / ".ssh/pcg-rig-audit-ed25519"),
           f"{REMOTE}@100.123.210.104"]
    # This file can only request an earlier stop and cannot name another VM.
    stop_command = shlex.join(["touch", "--", f"{stage}/stop-webrtc-pilot"])
    check = shlex.join(["cat", "--", f"{stage}/stream-session"])
    remote_session = await asyncio.create_subprocess_exec(*ssh, check, stdin=asyncio.subprocess.DEVNULL,
                                                            stdout=asyncio.subprocess.PIPE)
    output, _ = await remote_session.communicate()
    if remote_session.returncode or output.decode().strip() != str(session):
        raise RuntimeError("Rig 3 staged session mismatch")
    game_app_id = None
    if hostinger:
        manifest = shlex.quote(f"{stage}/game-build")
        game_probe = await asyncio.create_subprocess_exec(
            *ssh, f"if test -f {manifest}; then cat -- {manifest}; fi",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
        game_data, _ = await asyncio.wait_for(game_probe.communicate(), 12)
        if game_probe.returncode:
            raise RuntimeError("Could not verify the remote game manifest")
        if game_data:
            match = re.fullmatch(rb"(3240220|271590) ([0-9]+)\n", game_data)
            if not match or PILOT_BUILDS[int(match[1])] != match[2].decode():
                raise ValueError("The staged edition does not match an approved GTA build")
            game_app_id = int(match[1])
    marker = folder / "rig3-webrtc-pilot"
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(f"{session}\n")
    start_request = folder / f"{session}.start"
    reserved = False
    started = False
    recovered = False
    ready = False
    remote = None
    tracking = None
    relay = None

    async def stop_remote():
        proc = await asyncio.create_subprocess_exec(*ssh, stop_command, stdin=asyncio.subprocess.DEVNULL)
        return await proc.wait()

    async def monitor():
        while remote.returncode is None:
            try:
                with open_db() as conn:
                    state = conn.execute("SELECT state FROM sessions WHERE id=%s", (session,)).fetchone()
                if not state or state["state"] in ("STOPPING", "CLEANING", "COMPLETED", "FAILED"):
                    await stop_remote()
                    return
            except psycopg.Error:
                await stop_remote()
                return
            await asyncio.sleep(2)

    try:
        if hostinger:
            print("Hostinger pilot armed. Waiting for the owner to press Play.", flush=True)
            for _ in range(1200):
                if start_request.is_file():
                    break
                await asyncio.sleep(.5)
            else:
                print("Pilot start window expired. No GPU was stopped.", flush=True)
                return 0
        reserve(session, operator, slot, game_app_id)
        reserved = True
        relay = asyncio.create_task(serve(str(folder), str(session), RIG))
        command = shlex.join(["sudo", "-S", "-p", "", "/usr/bin/bash", f"{stage}/verify-remote-pci.sh",
                              slot, stage, "browser", remote_mode])
        remote = await asyncio.create_subprocess_exec(*ssh, command, stdin=sys.stdin,
                                                      stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        tracking = asyncio.create_task(monitor())
        async for raw in remote.stdout:
            line = raw.decode(errors="replace").strip()
            print(line, flush=True)
            started |= line == "PCG_PILOT_MINER_STOPPING"
            recovered |= line == f"Fresh accepted share from pearl-gpu-{slot}."
            targets = {"PCG_PILOT_MINER_STOPPING": "STOPPING_MINER", "PCG_PILOT_GPU_PREPARING": "PREPARING_GPU",
                       "PCG_PILOT_VM_CREATING": "CREATING_VM", "PCG_PILOT_VM_BOOTING": "BOOTING_VM",
                       "PCG_PILOT_STREAM_PREPARING": "PREPARING_STREAM", "GATEWAY_PROBE_READY": "READY"}
            if line == "PCG_PILOT_TEARDOWN":
                with open_db() as conn:
                    row = conn.execute("SELECT state FROM sessions WHERE id=%s FOR UPDATE", (session,)).fetchone()
                    if row["state"] not in ("STOPPING", "CLEANING", "COMPLETED", "FAILED"):
                        transition(conn, session, "STOPPING", reason="Pilot WebRTC încheiat")
                    conn.execute("DELETE FROM browser_grants WHERE session_id=%s", (session,))
            if line == "GATEWAY_PROBE_READY":
                upstream = folder / f"{session}.sock"
                if relay.done() or not upstream.is_socket():
                    raise RuntimeError("Controller relay unavailable")
                origin = "paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net"
                async with ClientSession(connector=UnixConnector(path=str(upstream)),
                                         timeout=ClientTimeout(total=8)) as http:
                    async with http.get(f"http://localhost/s/{session}/api/health", headers={"Host": origin}) as response:
                        if response.status != 200 or (await response.text()).strip() != "OK":
                            raise RuntimeError("Selkies health check through the relay failed")
            if line in targets:
                with open_db() as conn:
                    row = conn.execute("SELECT state FROM sessions WHERE id=%s FOR UPDATE", (session,)).fetchone()
                    if row["state"] in (*PHASES, "REQUESTED"):
                        state = targets[line]
                        advance(conn, RIG, GPU_SLOTS[slot], session, state,
                                stream_ready=state == "READY",
                                transport="webrtc" if state == "READY" else None)
                        ready |= state == "READY"
                        if ready:
                            print(f"Chrome: {dashboard}/gaming/session/{session}", flush=True)
        code = await remote.wait()
    finally:
        if remote and remote.returncode is None:
            await stop_remote()
            async for raw in remote.stdout:
                line = raw.decode(errors="replace").strip()
                print(line, flush=True)
                recovered |= line == f"Fresh accepted share from pearl-gpu-{slot}."
            await remote.wait()
        for task in (tracking, relay):
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        try:
            if reserved:
                with open_db() as conn:
                    row = conn.execute("SELECT state FROM sessions WHERE id=%s FOR UPDATE", (session,)).fetchone()
                    if row["state"] != "STOPPING":
                        transition(conn, session, "STOPPING", reason="Pilot WebRTC încheiat")
                    conn.execute("DELETE FROM browser_grants WHERE session_id=%s", (session,))
                    if not started or recovered:
                        transition(conn, session, "CLEANING")
                        settle(conn, session, "COMPLETED" if ready and recovered else "FAILED", cleanup_confirmed=True)
        finally:
            marker.unlink(missing_ok=True)
            start_request.unlink(missing_ok=True)
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("session", type=UUID)
    parser.add_argument("stage")
    parser.add_argument("operator", choices=["paul"])
    parser.add_argument("--hostinger", action="store_true")
    parser.add_argument("--slot", choices=GPU_SLOTS, default="c1")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.session, args.stage, args.operator, hostinger=args.hostinger, slot=args.slot)))
