"""Rig 2 integration client for the short-lived Rig 3 UDP pilot."""
import asyncio
import os
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from uuid import UUID

from aiohttp import ClientSession, DummyCookieJar, WSServerHandshakeError
from aiohttp.test_utils import TestServer
from werkzeug.security import generate_password_hash

from app import app, db
from stream_gateway import Gateway
from stream_relay import serve


async def main():
    session = UUID(os.environ["PCG_TEST_REMOTE_STREAM_SESSION"])
    origin = "https://dashboard.example.test"
    guest_origin = "https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net"
    dsn = os.environ["TEST_DATABASE_URL"]
    if not dsn.startswith("dbname=gaming_tests "):
        raise ValueError("Dedicated test database required")
    os.environ.update(DATABASE_URL=dsn, APP_ORIGIN=origin, STREAM_ORIGIN=origin)
    probe = runpy.run_path("guest/webrtc-local-probe.py")["probe"]
    account = None
    try:
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            username = "webrtc-" + session.hex
            email = username + "@example.test"
            password = session.hex
            account = conn.execute("INSERT INTO accounts(username,password,email,email_verified_at) VALUES (%s,%s,%s,now()) RETURNING id",
                (username, generate_password_hash(password), email)).fetchone()["id"]
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,1200,'CREDIT','WebRTC probe',%s)""", (account, session))
            conn.execute("""INSERT INTO sessions(id,account_id,state,rig,ready_at)
                VALUES (%s,%s,'READY','rig3',clock_timestamp())""", (session, account))
            conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))
        client = app.test_client()
        assert client.post("/api/login", json={"email": email, "password": password},
                           headers={"Origin": origin}).status_code == 200
        ticket = client.post(f"/api/sessions/{session}/ticket", headers={"Origin": origin}).json["ticket"]
        with TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            (assets / "index.html").write_text("WebRTC diagnostic")
            relay = asyncio.create_task(serve(directory, str(session), "rig3"))
            try:
                for _ in range(40):
                    if (Path(directory) / f"{session}.sock").is_socket():
                        break
                    if relay.done():
                        await relay
                    await asyncio.sleep(.1)
                gateway = Gateway(dsn, origin, origin, directory, assets, public=True,
                                  guest_origin=guest_origin, webrtc_trial=session)
                async with TestServer(gateway.app()) as server:
                    async with ClientSession(cookie_jar=DummyCookieJar()) as browser:
                        headers = {"Host": "dashboard.example.test", "Origin": origin}
                        url = server.make_url(f"/s/{session}/api/webrtc/signaling")
                        try:
                            async with browser.ws_connect(url, headers=headers):
                                raise AssertionError("Unauthenticated signaling succeeded")
                        except WSServerHandshakeError as error:
                            assert error.status == 403
                        exchange = await browser.post(server.make_url(f"/exchange/{session}"),
                            data={"ticket": ticket}, headers=headers, allow_redirects=False)
                        assert exchange.status == 303
                        headers["Cookie"] = "__Secure-pcg-stream=" + exchange.cookies["__Secure-pcg-stream"].value
                        await probe(str(url), origin, headers, expected_remote=("100.123.210.104", 52000))
            finally:
                relay.cancel()
                await asyncio.gather(relay, return_exceptions=True)
    finally:
        if account is not None:
            with db() as conn:
                conn.execute("DELETE FROM events WHERE session_id=%s", (session,))
                conn.execute("DELETE FROM sessions WHERE id=%s", (session,))
                conn.execute("DELETE FROM ledger WHERE request_id=%s", (session,))
                conn.execute("DELETE FROM login_tokens WHERE account_id=%s", (account,))
                conn.execute("DELETE FROM accounts WHERE id=%s", (account,))


if __name__ == "__main__":
    asyncio.run(main())
