"""Single-session relay from a local guest or a private rig to a Unix socket."""
import argparse
import asyncio
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import pwd
import shlex
from uuid import UUID
import os
import socket


REMOTE_RIGS = {
    "rig1": "192.0.2.22",
    "rig3": "192.0.2.23",
    "rig4": "192.0.2.24",
}
SSH_PIPE = r"""
import os, socket, stat, sys, threading
from pathlib import Path
from uuid import UUID

uid = os.getuid()
directory = Path(f"/run/user/{uid}/pcg-browser")
metadata = directory.lstat()
if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != uid or metadata.st_mode & 0o077:
    raise SystemExit(1)
target = directory / f"{UUID(sys.argv[1])}.sock"
try:
    metadata = target.lstat()
except FileNotFoundError:
    raise SystemExit(1)
if not stat.S_ISSOCK(metadata.st_mode) or metadata.st_uid != uid:
    raise SystemExit(1)
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
    connection.settimeout(5)
    connection.connect(str(target))
    connection.settimeout(None)

    def upload():
        try:
            while data := os.read(0, 65536):
                connection.sendall(data)
            connection.shutdown(socket.SHUT_WR)
        except OSError:
            connection.close()

    threading.Thread(target=upload, daemon=True).start()
    while data := connection.recv(65536):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
"""


async def transfer(source, target):
    while block := await source.read(65536):
        target.write(block)
        await target.drain()


async def serve(directory, session, address, owner=None):
    session = str(UUID(session))
    cid = int(address) if address.isdecimal() else None
    ssh = None
    if address in REMOTE_RIGS:
        account = pwd.getpwuid(owner if owner is not None else os.getuid())
        known_hosts = Path(account.pw_dir) / ".ssh/known_hosts"
        key = Path(account.pw_dir) / ".ssh/pcg-rig-audit-ed25519"
        operator = f"pilot-ioan-somesan-rig-ai-{address[-1]}"
        ssh = ["ssh", "-T", "-x", "-i", str(key), "-o", "BatchMode=yes",
               "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
               "-o", "ClearAllForwardings=yes",
               "-o", f"UserKnownHostsFile={known_hosts}", "-o", "ConnectTimeout=5",
               "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2",
               f"{operator}@{REMOTE_RIGS[address]}", shlex.join(["python3", "-I", "-c", SSH_PIPE, session])]
    elif cid is not None:
        if not 3 <= cid < 2**32 - 1:
            raise ValueError("Invalid guest CID")
    elif IPv4Address(address) not in IPv4Network("192.0.2.25/10"):
        raise ValueError("A Tailscale guest address is required")
    path = Path(directory).resolve() / f"{session}.sock"
    limit = asyncio.Semaphore(32)

    async def handle(reader, writer):
        async with limit:
            peer = None
            process = None
            relays = []
            try:
                if ssh:
                    process = await asyncio.create_subprocess_exec(*ssh, stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE)
                    remote, peer = process.stdout, process.stdin
                elif cid is None:
                    remote, peer = await asyncio.wait_for(asyncio.open_connection(address, 8080), 5)
                else:
                    def dial():
                        channel = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
                        try:
                            channel.settimeout(5)
                            channel.connect((cid, 3998))
                            return channel
                        except BaseException:
                            channel.close()
                            raise
                    channel = await asyncio.to_thread(dial)
                    remote, peer = await asyncio.open_connection(sock=channel)

                relays = [asyncio.create_task(transfer(reader, peer)),
                          asyncio.create_task(transfer(remote, writer))]
                await asyncio.wait(relays, return_when=asyncio.FIRST_COMPLETED)
            except (ConnectionError, TimeoutError):
                pass
            finally:
                for task in relays:
                    task.cancel()
                await asyncio.gather(*relays, return_exceptions=True)
                writer.close()
                if peer:
                    peer.close()
                if process and process.returncode is None:
                    try:
                        process.terminate()
                        await asyncio.wait_for(process.wait(), 3)
                    except ProcessLookupError:
                        pass
                    except TimeoutError:
                        process.kill()
                        await process.wait()

    if os.path.lexists(path):
        raise FileExistsError(path)
    server = await asyncio.start_unix_server(handle, path=str(path))
    if owner is not None:
        os.chown(path, owner, -1)
    os.chmod(path, 0o660)
    try:
        async with server:
            await server.serve_forever()
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory")
    parser.add_argument("session")
    parser.add_argument("upstream", help="Local guest CID, Tailscale guest IPv4, or configured remote rig")
    parser.add_argument("--owner", type=int)
    args = parser.parse_args()
    os.umask(0o117)
    asyncio.run(serve(args.directory, args.session, args.upstream, args.owner))
