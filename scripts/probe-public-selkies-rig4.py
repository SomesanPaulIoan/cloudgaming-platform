"""Run the real Selkies media receiver on Rig 4 over public IPv4.

The stdio link carries only HTTP/WebSocket signaling. Media sockets bind the
Rig 4 LAN address and the nominated remote address must be the Rig 3 public IP.
"""
import asyncio
import os
from pathlib import Path
import runpy
import sys
from uuid import UUID

from selkies.ice import ice

ORIGIN = "https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net"


async def main(directory, session, source_rig="rig3"):
    routes = {
        "rig1": ("192.168.1.137", ("86.125.131.3", 50000)),
        "rig2": ("192.168.1.137", ("86.125.131.3", 51000)),
        "rig3": ("192.168.1.137", ("86.125.131.3", 52000)),
        "rig4": ("192.168.1.115", ("86.124.100.90", 50000)),
    }
    receiver_ip, expected_remote = routes[source_rig]
    directory = Path(directory)
    session = UUID(session)
    probe = runpy.run_path(str(directory / "webrtc-local-probe.py"))["probe"]
    ice.get_host_addresses = lambda *_, **__: [receiver_ip]
    pipe = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(pipe), sys.stdin.buffer)
    used = False

    async def forward(reader, writer):
        nonlocal used
        if used:
            writer.close()
            return
        used = True

        async def upstream():
            while data := await reader.read(65536):
                await asyncio.to_thread(sys.stdout.buffer.write, data)
                await asyncio.to_thread(sys.stdout.buffer.flush)

        async def downstream():
            while data := await pipe.read(65536):
                writer.write(data)
                await writer.drain()

        tasks = [asyncio.create_task(upstream()), asyncio.create_task(downstream())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            writer.close()

    server = await asyncio.start_server(forward, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        endpoint = f"http://127.0.0.1:{port}/s/{session}/api/webrtc/signaling"
        # Keep stdout exclusively for the signaling tunnel.
        stdout = sys.stdout
        class ProbeOutput:
            buffer = stdout.buffer

            def write(self, text):
                return sys.stderr.write(text)

            def flush(self):
                sys.stderr.flush()

        sys.stdout = ProbeOutput()
        try:
            await probe(endpoint, ORIGIN, {"Host": ORIGIN.removeprefix("https://")},
                        expected_remote=expected_remote,
                        decoder_path=str(directory / "ffmpeg-linux-x86_64-v7.0.2"))
        finally:
            sys.stdout = stdout


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
