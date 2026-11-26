"""Forward a single fixed TCP upstream, optionally through localhost SOCKS5."""
import argparse
import asyncio
from ipaddress import IPv4Address
import logging
import struct


async def transfer(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


async def open_upstream(target, port, socks_port):
    if not socks_port:
        return await asyncio.open_connection(target, port)
    reader, writer = await asyncio.open_connection("127.0.0.1", socks_port)
    try:
        writer.write(b"\x05\x01\x00")
        await writer.drain()
        if await reader.readexactly(2) != b"\x05\x00":
            raise OSError("SOCKS negotiation failed")
        writer.write(b"\x05\x01\x00\x01" + IPv4Address(target).packed + struct.pack("!H", port))
        await writer.drain()
        version, status, reserved, kind = await reader.readexactly(4)
        if (version, status, reserved) != (5, 0, 0):
            raise OSError(f"SOCKS upstream failed ({status})")
        if kind == 1:
            remaining = 4
        elif kind == 4:
            remaining = 16
        elif kind == 3:
            remaining = (await reader.readexactly(1))[0]
        else:
            raise OSError("SOCKS returned an invalid address type")
        await reader.readexactly(remaining + 2)
        return reader, writer
    except BaseException:
        writer.close()
        raise


async def run(options):
    active = set()
    async def handle(reader, writer):
        peer = writer.get_extra_info("peername")
        if not peer or peer[0] != options.peer or len(active) >= 64:
            writer.close()
            return
        current = asyncio.current_task()
        active.add(current)
        upstream = None
        tasks = ()
        try:
            data, upstream = await asyncio.wait_for(
                open_upstream(options.target, options.target_port, options.socks_port), 5)
            tasks = (asyncio.create_task(transfer(reader, upstream)),
                     asyncio.create_task(transfer(data, writer)))
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                await task
        except (OSError, TimeoutError, asyncio.IncompleteReadError) as error:
            logging.warning("Control uplink: %s", error)
        finally:
            for task in tasks:
                task.cancel()
            if upstream:
                upstream.close()
            writer.close()
            active.discard(current)
            await asyncio.gather(*tasks, return_exceptions=True)

    async with await asyncio.start_server(handle, options.bind, options.port) as server:
        await server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for address in ("bind", "peer", "target"):
        parser.add_argument(f"--{address}", required=True, type=lambda ip: str(IPv4Address(ip)))
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--target-port", required=True, type=int)
    parser.add_argument("--socks-port", type=int)
    asyncio.run(run(parser.parse_args()))
