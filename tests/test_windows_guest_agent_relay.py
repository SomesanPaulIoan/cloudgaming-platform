"""The virtio-serial host socket stays connected across independent probes."""
import asyncio
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

ROOT = Path(__file__).resolve().parents[1]
relay = run_path(str(ROOT / "scripts/windows-guest-agent-relay.py"))["relay"]


class GuestAgentRelayTest(IsolatedAsyncioTestCase):
    async def test_sequential_clients_reuse_the_backend(self):
        with TemporaryDirectory() as directory:
            transport = Path(directory) / "qemu.sock"
            endpoint = Path(directory) / "probe.sock"
            backend_connections = []

            async def guest(reader, writer):
                backend_connections.append(writer)
                while command := await reader.readline():
                    writer.write(command)
                    await writer.drain()
                writer.close()
                await writer.wait_closed()

            async with await asyncio.start_unix_server(guest, transport):
                agent = asyncio.create_task(relay(transport, endpoint))
                try:
                    async with asyncio.timeout(2):
                        while not endpoint.exists():
                            await asyncio.sleep(.01)
                        for nonce in range(3):
                            reader, writer = await asyncio.open_unix_connection(endpoint)
                            command = f"sync-{nonce}\n".encode()
                            writer.write(command)
                            await writer.drain()
                            self.assertEqual(await reader.readline(), command)
                            writer.write_eof()
                            await reader.read()
                            writer.close()
                            await writer.wait_closed()
                        self.assertEqual(len(backend_connections), 1)
                        backend_connections[0].close()
                        await agent
                    self.assertFalse(endpoint.exists())
                finally:
                    if not agent.done():
                        agent.cancel()
                        await asyncio.gather(agent, return_exceptions=True)
