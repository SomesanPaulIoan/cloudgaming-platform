"""Relay host-only virtio-vsock to Selkies loopback inside a guest."""
import asyncio
import socket


async def main():
    listener = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
    listener.bind((socket.VMADDR_CID_ANY, 3998))
    listener.listen(32)
    listener.setblocking(False)
    loop = asyncio.get_running_loop()
    limit = asyncio.Semaphore(24)

    async def transfer(reader, writer):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()

    async def handle(connection):
        writer = peer = None
        tasks = []
        async with limit:
            try:
                reader, writer = await asyncio.open_connection(sock=connection)
                remote, peer = await asyncio.open_connection("127.0.0.1", 8080)
                tasks = [asyncio.create_task(transfer(reader, peer)),
                         asyncio.create_task(transfer(remote, writer))]
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            except OSError:
                pass
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                for stream in (writer, peer):
                    if stream:
                        stream.close()
                connection.close()

    with listener:
        while True:
            conn, address = await loop.sock_accept(listener)
            if address[0] == socket.VMADDR_CID_HOST:
                asyncio.create_task(handle(conn))
            else:
                conn.close()


asyncio.run(main())
