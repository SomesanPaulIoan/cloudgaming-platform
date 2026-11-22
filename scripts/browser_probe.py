"""Require a real full-frame video message from the Selkies pilot and active NVENC."""
import argparse
import asyncio
import json
import sys

from aiohttp import ClientSession, ClientTimeout, UnixConnector, WSMsgType


async def probe(socket, session, origin, domain, *, diagnostic_socket=None):
    guest_exec = [sys.executable, "scripts/guest_exec.py"]
    if diagnostic_socket is not None:
        guest_exec += ["--diagnostic-socket", diagnostic_socket]
    async with ClientSession(connector=UnixConnector(path=socket),
                             timeout=ClientTimeout(total=25)) as client:
        async with client.ws_connect(f"http://localhost/s/{session}/api/websockets",
            origin=origin, headers={"Host": origin.removeprefix("https://")}) as ws:
            await ws.send_str("SETTINGS," + json.dumps({
                "displayId": "primary", "tabId": "hardware-preflight",
                "encoder": "h264enc", "initialClientWidth": 1920,
                "initialClientHeight": 1080, "framerate": 60,
            }))
            await ws.send_str("START_VIDEO")
            async with asyncio.timeout(18):
                async for event in ws:
                    if event.type == WSMsgType.BINARY and event.data[:1] == b"\x04":
                        process = await asyncio.create_subprocess_exec(
                            *guest_exec, domain, "--",
                            "/usr/bin/nvidia-smi", "--query-gpu=encoder.stats.sessionCount",
                            "--format=csv,noheader,nounits", stdout=asyncio.subprocess.PIPE)
                        stdout, _ = await process.communicate()
                        if process.returncode == 0 and stdout.strip().isdigit() and int(stdout) >= 1:
                            print(f"Selkies video payload {len(event.data)} bytes, NVENC sessions {int(stdout)}")
                            return
            raise RuntimeError("No video with an active NVENC session")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("socket")
    parser.add_argument("session")
    parser.add_argument("origin")
    parser.add_argument("domain")
    parser.add_argument("--diagnostic-socket")
    args = parser.parse_args()
    asyncio.run(probe(args.socket, args.session, args.origin, args.domain, diagnostic_socket=args.diagnostic_socket))
