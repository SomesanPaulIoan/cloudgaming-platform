"""Serve isolated Rig 4 pilot streams through the existing authenticated gateway."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile
import signal
import ssl
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from aiohttp import web
from psycopg import AsyncConnection
from psycopg.conninfo import conninfo_to_dict

from stream_gateway import Gateway
from stream_relay import staging_command, serve


async def provision_sessions(dsn, sessions, emails):
    if (not 2 <= len(sessions) <= 5 or len(set(sessions)) != len(sessions)
            or len(set(emails)) != len(sessions) or len(emails) != len(sessions)
            or any(not email.endswith("@example.test") for email in emails)):
        raise ValueError("Use one distinct verified example.test account per pilot session")
    async with await AsyncConnection.connect(dsn) as conn:
        for email in sorted(emails):
            await conn.execute("SELECT id FROM accounts WHERE email=%s FOR UPDATE", (email,))
        for session, email in zip(sessions, emails, strict=True):
            account = await (await conn.execute("""SELECT id FROM accounts
                WHERE email=%s AND email_verified_at IS NOT NULL AND NOT admin
                AND NOT EXISTS (SELECT 1 FROM account_access_requests
                    WHERE account_id=accounts.id AND approved_at IS NULL)""", (email,))).fetchone()
            if not account:
                raise RuntimeError("Expected a verified, approved, non-admin QA account")
            await conn.execute("""INSERT INTO sessions
                (id,account_id,rig,state,ready_at,protected_until)
                VALUES (%s,%s,%s,'READY',clock_timestamp(),clock_timestamp()+interval '15 minutes')""",
                (session, account[0], f"qa-pilot-{session}"))
            await conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,900,'CREDIT','Hardware staging fixture',%s)""", (account[0], uuid4()))
            await conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))


async def revoke_sessions(dsn, sessions):
    async with await AsyncConnection.connect(dsn, connect_timeout=3) as conn:
        for session in sessions:
            await conn.execute("""WITH closed AS (
                UPDATE sessions SET state='COMPLETED', ended_at=clock_timestamp(),
                    reason='Staging gateway stopped'
                WHERE id=%s AND rig=%s AND state NOT IN ('COMPLETED','FAILED') RETURNING id
            ) INSERT INTO events(session_id,state,detail)
              SELECT id,'COMPLETED','Staging gateway stopped' FROM closed""",
                (session, f"qa-pilot-{session}"))
            await conn.execute("""DELETE FROM browser_grants g USING sessions s
                WHERE g.session_id=s.id AND s.id=%s AND s.rig=%s""",
                (session, f"qa-pilot-{session}"))


READINESS_CHECK = r"""
from pathlib import Path
from uuid import UUID
import sys, stat
rig = sys.argv[1]
if rig not in ("rig1", "rig2", "rig3", "rig4"):
    raise SystemExit(4)
run, session = map(UUID, sys.argv[2:])
root = Path("/var/tmp") / f"p{rig[-1]}-{run.hex[:12]}"
directory = root / str(session)
marker = directory / "verified-video.json"
try:
    for path in (root, directory):
        entry = path.lstat()
        if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != 0 or entry.st_mode & 0o027:
            raise SystemExit(4)
    entry = marker.lstat()
    if not stat.S_ISREG(entry.st_mode) or entry.st_uid != 0 or entry.st_mode & 0o027 or entry.st_size > 1024:
        raise SystemExit(4)
    with marker.open("rb") as source:
        sys.stdout.buffer.write(source.read(1024))
except FileNotFoundError:
    raise SystemExit(3)
"""


async def read_readiness(run, session, rig):
    argv = staging_command(rig, ["python3", "-I", "-c", READINESS_CHECK, rig, str(run), str(session)])
    process = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        data, _ = await asyncio.wait_for(process.communicate(), 10)
    finally:
        if process.returncode is None:
            process.terminate()
            await process.wait()
    if process.returncode == 3:
        return False
    if process.returncode:
        raise OSError("Rig 4 readiness check failed")
    evidence = json.loads(data)
    return (
        evidence.get("session") == str(session)
        and type(evidence.get("payload_bytes")) is int and evidence["payload_bytes"] > 0
        and type(evidence.get("nvenc_sessions")) is int and evidence["nvenc_sessions"] > 0
    )


async def publish_when_ready(dsn, args):
    deadline = asyncio.get_running_loop().time() + 360
    while asyncio.get_running_loop().time() < deadline:
        try:
            ready = await asyncio.gather(*(read_readiness(args.run, sid, args.rig) for sid in args.sessions))
        except (OSError, TimeoutError, ValueError):
            ready = []
        if ready and all(ready):
            await provision_sessions(dsn, args.sessions, args.provision_accounts)
            print("All QA sessions have verified Selkies video and NVENC", flush=True)
            return
        await asyncio.sleep(2)
    raise TimeoutError("QA sessions were not published without confirmed video and NVENC")


STOP_REQUEST = r"""
import os, stat, sys
from pathlib import Path
from uuid import UUID
rig = sys.argv[1]
if rig not in ("rig1", "rig2", "rig3", "rig4"):
    raise SystemExit(4)
run, session = map(UUID, sys.argv[2:])
root = Path("/var/tmp") / f"p{rig[-1]}-{run.hex[:12]}"
directory = root / str(session)
for path in (root, directory):
    entry = path.lstat()
    if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != 0 or entry.st_mode & 0o027:
        raise SystemExit(4)
sockets = directory / "qemu"
entry = sockets.lstat()
if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.getuid() or entry.st_mode & 0o077:
    raise SystemExit(4)
try:
    fd = os.open(sockets / "stop-requested", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
except FileExistsError:
    entry = (sockets / "stop-requested").lstat()
    if not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.getuid():
        raise SystemExit(4)
else:
    os.close(fd)
"""


async def stopping_sessions(dsn, sessions):
    async with await AsyncConnection.connect(dsn, connect_timeout=3) as conn:
        rows = await conn.execute("""SELECT id,rig FROM sessions
            WHERE id=ANY(%s) AND state='STOPPING'""", (list(sessions),))
        return {session for session, rig in await rows.fetchall() if rig == f"qa-pilot-{session}"}


async def send_stop_request(run, session, rig):
    argv = staging_command(rig, ["python3", "-I", "-c", STOP_REQUEST, rig, str(run), str(session)])
    process = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        if await asyncio.wait_for(process.wait(), 10):
            raise OSError("Could not deliver the Rig 4 stop request")
    finally:
        if process.returncode is None:
            process.terminate()
            await process.wait()


async def watch_readiness(dsn, args):
    remaining = set(args.sessions)
    delivered = set()
    while remaining:
        await asyncio.sleep(2)
        pending = await stopping_sessions(dsn, remaining)
        for session in tuple(remaining):
            try:
                ready = await read_readiness(args.run, session, args.rig)
                if ready and session in pending - delivered:
                    await send_stop_request(args.run, session, args.rig)
                    delivered.add(session)
            except (OSError, TimeoutError, ValueError):
                continue
            if not ready:
                await revoke_sessions(dsn, [session])
                remaining.remove(session)


def tls_context(args):
    if args.tls_cert is None and args.tls_key is None:
        return None
    if args.tls_cert is None or args.tls_key is None:
        raise ValueError("Supply both TLS certificate and key")
    origin = urlsplit(args.origin)
    if (args.origin != args.dashboard or origin.scheme != "https"
            or origin.hostname not in {"localhost", "127.0.0.1"} or origin.port != args.port
            or origin.username is not None or origin.path or origin.query or origin.fragment):
        raise ValueError("Direct TLS requires one loopback HTTPS origin matching the gateway port")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(args.tls_cert, args.tls_key)
    return context


async def serve_pilot(args):
    dsn = os.environ["PCG_STAGING_DATABASE_URL"]
    target = conninfo_to_dict(dsn)
    host = Path(target.get("host", ""))
    if ({"hostaddr", "service"} & target.keys()
            or not target.get("dbname", "").startswith("scheduling_")
            or target.get("port") != "55496" or not host.is_absolute()
            or host.parent != Path("/tmp") or not host.name.startswith("pcg-scheduling-qa.")):
        raise ValueError("Pilot gateway requires the isolated scheduling PostgreSQL socket")
    if (not 2 <= len(args.sessions) <= 5 or args.sessions[0] != args.run
            or len(set(args.sessions)) != len(args.sessions)):
        raise ValueError("Expected two to five distinct pilot UUIDs, beginning with the run UUID")
    if args.provision_accounts and len(args.provision_accounts) != len(args.sessions):
        raise ValueError("Expected one QA account per pilot session")
    context = tls_context(args)
    with tempfile.TemporaryDirectory(prefix="pcg-gateway-qa-") as sockets:
        gateway = Gateway(dsn, args.dashboard, args.origin, sockets, args.assets,
                          dashboard_port=args.dashboard_port, guest_origin="https://localhost")
        runner = web.AppRunner(gateway.app(), access_log=None)
        relays = [asyncio.create_task(serve(sockets, str(session), args.rig, staging_run=args.run))
                  for session in args.sessions]
        published = False
        try:
            await runner.setup()
            await web.TCPSite(runner, "127.0.0.1", args.port, ssl_context=context).start()
            print(f"Staging, loopback only: {args.port}", flush=True)
            if args.provision_accounts:
                await publish_when_ready(dsn, args)
                published = True
                relays.append(asyncio.create_task(watch_readiness(dsn, args)))
            await asyncio.gather(*relays)
        finally:
            try:
                if published:
                    await revoke_sessions(dsn, args.sessions)
            finally:
                for relay in relays:
                    relay.cancel()
                await asyncio.gather(*relays, return_exceptions=True)
                await runner.cleanup()


async def run_until_shutdown(args):
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(serve_pilot(args))
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        pass
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rig", default="rig4", choices=("rig1", "rig2", "rig3", "rig4"))
    parser.add_argument("run", type=UUID)
    parser.add_argument("sessions", type=UUID, nargs="+")
    parser.add_argument("--dashboard", required=True, help="Staging dashboard HTTPS origin")
    parser.add_argument("--origin", required=True, help="Staging player HTTPS origin")
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    parser.add_argument("--provision-accounts", nargs="+", metavar="QA_EMAIL")
    parser.add_argument("--port", type=int, default=18874)
    parser.add_argument("--dashboard-port", type=int, default=18875)
    asyncio.run(run_until_shutdown(parser.parse_args()))


if __name__ == "__main__":
    main()
