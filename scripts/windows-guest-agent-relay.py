"""Keep the QEMU virtio-serial host transport connected between QA probes."""
import argparse
import asyncio
import os
from pathlib import Path


async def relay(transport, endpoint):
    backend, backend_writer = await asyncio.open_unix_connection(transport)
    active_writer = None

    async def probe(reader, writer):
        nonlocal active_writer
        if active_writer is not None:
            if not active_writer.is_closing():
                writer.close()
                await writer.wait_closed()
                return
            active_writer = None
        active_writer = writer
        try:
            while data := await reader.read(65536):
                backend_writer.write(data)
                await backend_writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            if active_writer is writer:
                active_writer = None
            writer.close()
            await writer.wait_closed()

    # Keep draining replies even when a probe disconnects during a guest command.
    # The next probe calls guest-sync-delimited before issuing a command.
    try:
        async with await asyncio.start_unix_server(probe, endpoint):
            while data := await backend.read(65536):
                writer = active_writer
                if writer is None:
                    continue
                try:
                    writer.write(data)
                    await asyncio.wait_for(writer.drain(), 1)
                except (ConnectionError, OSError, TimeoutError):
                    writer.close()
    finally:
        backend_writer.close()
        await backend_writer.wait_closed()
        endpoint.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transport", type=Path)
    parser.add_argument("endpoint", type=Path)
    options = parser.parse_args()
    os.umask(0o077)
    asyncio.run(relay(options.transport, options.endpoint))
