"""Controller-side signaling bridge for the isolated Rig 4 receiver."""
import asyncio
import os
from pathlib import Path
import re
import shlex
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

from stream_relay import serve


async def copy(src, dst):
    while payload := await src.read(65536):
        dst.write(payload)
        await dst.drain()


async def main(session, remote_directory, source_rig="rig3"):
    receivers = {"rig1": ("4", "100.80.13.40"), "rig2": ("4", "100.80.13.40"), "rig3": ("4", "100.80.13.40"), "rig4": ("3", "100.123.210.104")}
    receiver, peer = receivers[source_rig]
    session = str(UUID(session))
    if not re.fullmatch(rf"/home/paul-ioan-somesan-rig-ai-{receiver}/pcg-public-rtc\.[A-Za-z0-9]{{8}}", remote_directory):
        raise ValueError("Unexpected remote probe directory")
    key = str(Path.home() / ".ssh/pcg-rig-audit-ed25519")
    command = shlex.join(["env", f"PYTHONPATH={remote_directory}/site", "python3",
        f"{remote_directory}/probe-public-selkies-rig4.py", remote_directory, session, source_rig])
    with TemporaryDirectory() as staging:
        relay = (asyncio.create_task(serve(staging, session, source_rig))
                 if source_rig != "rig2" else None)
        remote = None
        tasks = []
        writer = None
        try:
            socket_dir = (Path(staging) if relay else Path(f"/run/user/{os.getuid()}/pcg-browser"))
            address = socket_dir / f"{session}.sock"
            for _ in range(30):
                if address.is_socket():
                    break
                if relay and relay.done():
                    await relay
                await asyncio.sleep(.1)
            reader, writer = await asyncio.open_unix_connection(address)
            remote = await asyncio.create_subprocess_exec("ssh", "-T", "-i", key, "-o", "IdentitiesOnly=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes",
                f"paul-ioan-somesan-rig-ai-{receiver}@{peer}", command,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            tasks = [asyncio.create_task(copy(remote.stdout, writer)),
                     asyncio.create_task(copy(reader, remote.stdin))]
            return await asyncio.wait_for(remote.wait(), 50)
        finally:
            if remote and remote.returncode is None:
                remote.terminate()
                await remote.wait()
            if writer:
                writer.close()
            if relay:
                tasks.append(relay)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(*sys.argv[1:])))
