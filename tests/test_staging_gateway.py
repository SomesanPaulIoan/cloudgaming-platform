import asyncio
import os
from pathlib import Path
from contextlib import AsyncExitStack
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from aiohttp import ClientSession, DummyCookieJar, WSMsgType, web
from aiohttp.test_utils import TestServer
from werkzeug.security import generate_password_hash

from app import app, db
from stream_gateway import COOKIE, Gateway
from browser_sessions import session_origin


DSN = os.environ.get("TEST_DATABASE_URL")
DASH = "https://dashboard.example.test"
PLAYER = "https://player.example.test"


@unittest.skipUnless(DSN, "requires isolated PostgreSQL")
class StagingGatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_five_provisioned_users_stream_independently(self):
        sessions = [uuid4() for _ in range(5)]
        emails = [f"{uuid4().hex}@example.test" for _ in sessions]
        code = runpy.run_path("scripts/rig4-staging-gateway.py")
        provision = code["provision_sessions"]
        with patch.dict(os.environ, DATABASE_URL=DSN, APP_ORIGIN=DASH, STREAM_ORIGIN=PLAYER):
            with db() as conn:
                conn.execute(Path("schema.sql").read_text())
                for email in emails:
                    conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at,access_status)
                        VALUES (%s,%s,%s,clock_timestamp(),'APPROVED')""",
                        (email, generate_password_hash("isolated-qa-password"), email))
            await provision(DSN, sessions, emails)
            tickets = []
            accounts = []
            for index, email in enumerate(emails):
                client = app.test_client()
                accounts.append(client)
                login = client.post("/api/login", json={"email": email, "password": "isolated-qa-password"},
                                    headers={"Origin": DASH})
                self.assertEqual(login.status_code, 200)
                foreign = client.post(f"/api/sessions/{sessions[(index + 1) % len(sessions)]}/ticket", headers={"Origin": DASH})
                self.assertEqual(foreign.status_code, 404)
                own = client.post(f"/api/sessions/{sessions[index]}/ticket", headers={"Origin": DASH})
                self.assertEqual(own.status_code, 200)
                tickets.append(own.json["ticket"])

        with TemporaryDirectory() as directory:
            origins = [session_origin(PLAYER, sid) for sid in sessions]

            async with AsyncExitStack() as cleanup:
                for session in sessions:
                    async def upstream(request, expected=session):
                        self.assertEqual(request.match_info["session"], str(expected))
                        return web.Response(text=str(expected))

                    async def echo(request, expected=session):
                        self.assertEqual(request.match_info["session"], str(expected))
                        ws = web.WebSocketResponse()
                        await ws.prepare(request)
                        async for message in ws:
                            if message.type == WSMsgType.BINARY:
                                await ws.send_bytes(expected.bytes + message.data)
                        return ws

                    source = web.Application()
                    source.router.add_get("/s/{session}/", upstream)
                    source.router.add_get("/s/{session}/api/websockets", echo)
                    runner = web.AppRunner(source)
                    await runner.setup()
                    cleanup.push_async_callback(runner.cleanup)
                    await web.UnixSite(runner, f"{directory}/{session}.sock").start()
                async with TestServer(Gateway(DSN, DASH, PLAYER, directory).app()) as server:
                    async with ClientSession(cookie_jar=DummyCookieJar()) as client:
                        hosts = [origin.removeprefix("https://") for origin in origins]
                        leases = []
                        for index, session in enumerate(sessions):
                            url = server.make_url(f"/exchange/{session}")
                            headers = {"Host": hosts[index], "Origin": DASH}
                            async with client.post(url, headers=headers, data={"ticket": tickets[(index + 1) % len(sessions)]},
                                                   allow_redirects=False) as rejected:
                                self.assertEqual(rejected.status, 403)
                            async with client.post(url, headers=headers, data={"ticket": tickets[index]},
                                                   allow_redirects=False) as accepted:
                                self.assertEqual(accepted.status, 303)
                                leases.append(accepted.cookies[COOKIE].value)
                        for index, session in enumerate(sessions):
                            url = server.make_url(f"/s/{session}/")
                            for owner in (index, (index + 1) % len(sessions)):
                                headers = {"Host": hosts[index], "Cookie": f"{COOKIE}={leases[owner]}"}
                                async with client.get(url, headers=headers) as response:
                                    self.assertEqual(response.status, 200 if owner == index else 403)
                                    if owner == index:
                                        self.assertEqual(await response.text(), str(session))

                        async with AsyncExitStack() as streams:
                            channels = []
                            for session, host, origin, lease in zip(
                                    sessions, hosts, origins, leases):
                                channel = await streams.enter_async_context(client.ws_connect(
                                    server.make_url(f"/s/{session}/api/websockets"),
                                    headers={"Host": host, "Cookie": f"{COOKIE}={lease}"},
                                    origin=origin))
                                channels.append(channel)
                            await asyncio.gather(*(channel.send_bytes(b"frame") for channel in channels))
                            frames = await asyncio.gather(*(channel.receive_bytes(timeout=3)
                                                           for channel in channels))
                            self.assertEqual(frames, [session.bytes + b"frame" for session in sessions])
                            with patch.dict(os.environ, DATABASE_URL=DSN, APP_ORIGIN=DASH, STREAM_ORIGIN=PLAYER):
                                path = f"/api/sessions/{sessions[0]}/stop"
                                self.assertEqual(accounts[1].post(path, headers={"Origin": DASH}).status_code, 404)
                                self.assertEqual(accounts[0].post(path, headers={"Origin": DASH}).status_code, 200)
                            pending = await code["stopping_sessions"](DSN, sessions)
                            self.assertEqual(pending, {sessions[0]})
                            await code["revoke_sessions"](DSN, sessions[:1])
                            closed = await channels[0].receive(timeout=8)
                            self.assertIn(closed.type, {WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING})
                            for session, channel in zip(sessions[1:], channels[1:], strict=True):
                                await channel.send_bytes(b"survived")
                                self.assertEqual(await channel.receive_bytes(timeout=3),
                                                 session.bytes + b"survived")

                        # The gateway must reject existing leases immediately after
                        # the QA process closes, without waiting for expiration.
                        await code["revoke_sessions"](DSN, sessions)
                        for session, host, lease in zip(sessions, hosts, leases):
                            async with client.get(server.make_url(f"/s/{session}/"),
                                                  headers={"Host": host, "Cookie": f"{COOKIE}={lease}"}) as response:
                                self.assertEqual(response.status, 403)
