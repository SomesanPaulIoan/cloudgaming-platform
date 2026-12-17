"""HTTPS ingress companion for Selkies. Upstreams are local, operator-owned Unix sockets."""
import asyncio
import hashlib
import base64
import re
import os
import logging
from pathlib import Path
import secrets
import stat
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, UnixConnector, WSMsgType, web
from psycopg import AsyncConnection, connect
from psycopg.rows import dict_row
from yarl import URL

from browser_sessions import configured_pilot, digest, public_pilot_enabled, reap, secure_origin, session_origin

import scheduling
from game_vault import MAX_UPLOAD
from stream_relay import serve

COOKIE = "__Host-pcg-stream"
MAX_FRAME = 8 * 1024 * 1024
VALID = """
  FROM browser_grants t JOIN login_tokens l ON l.token_hash=t.login_hash
  JOIN sessions s ON s.id=t.session_id AND s.account_id=l.account_id
  JOIN browser_streams b ON b.session_id=s.id
  WHERE t.token_hash=%s AND t.kind=%s
    AND t.expires_at>clock_timestamp() AND l.expires_at>clock_timestamp()
    AND s.state IN ('READY','DISCONNECTED')
    AND NOT EXISTS (SELECT 1 FROM gpu_bookings booked WHERE booked.id=s.booking_id
                    AND booked.starts_at>clock_timestamp())
    AND (s.disconnect_deadline IS NULL OR s.disconnect_deadline>clock_timestamp())
    AND (SELECT paid_until FROM session_access_deadline WHERE id=s.id)>clock_timestamp()
"""
CSP = "frame-ancestors {dashboard}; base-uri 'self'; form-action 'self'; object-src 'none'"


class Gateway:
    def __init__(self, dsn, dashboard, origin, sockets, assets=None, *,
                 dashboard_port=8875, guest_origin=None, public=False, webrtc_trial=None):
        self.dsn = dsn
        self.webrtc_trial = UUID(str(webrtc_trial)) if webrtc_trial else None
        self.dashboard_port = int(dashboard_port)
        self.guest_origin = secure_origin(guest_origin) if guest_origin else None
        self.public = public
        if public and (dashboard != origin or not self.guest_origin):
            raise ValueError("Public gateway requires a separate private guest origin")
        self.dashboard = dashboard
        self.origin = origin
        self.site = secure_origin(origin)
        self.single_origin = origin == dashboard
        self.assets = Path(assets).resolve(strict=True) if assets and self.single_origin else None
        if self.site.hostname == secure_origin(dashboard).hostname and not self.assets:
            raise ValueError("Same-origin mode requires verified local Selkies assets")
        self.script_hashes = ""
        if self.assets:
            index = (self.assets / "index.html").read_bytes()
            for inline in re.findall(rb"<script>(.*?)</script>", index, re.DOTALL):
                self.script_hashes += " 'sha256-" + base64.b64encode(hashlib.sha256(inline).digest()).decode() + "'"
        self.sockets = Path(sockets).resolve()
        self.remote_relays = {}

    def pilot_session(self):
        return self.webrtc_trial or configured_pilot(self.sockets)

    def public_pilot_allowed(self, session):
        return bool(self.webrtc_trial or public_pilot_enabled(
            self.origin, os.environ.get("PCG_PUBLIC_WEBRTC_PILOT"), session
        ))

    async def uses_webrtc(self, session):
        if session == self.pilot_session():
            return True
        async with await self.connect() as conn:
            row = await (await conn.execute(
                "SELECT transport FROM browser_streams WHERE session_id=%s", (session,)
            )).fetchone()
        return bool(row and row["transport"] == "webrtc")

    async def connect(self):
        return await AsyncConnection.connect(self.dsn, row_factory=dict_row, connect_timeout=3)

    def request_session(self, request):
        try:
            session = UUID(request.match_info["session"])
        except ValueError:
            raise web.HTTPNotFound() from None
        origin = self.origin if self.single_origin else session_origin(self.origin, session)
        if request.match_info["session"] != str(session) or request.host != secure_origin(origin).netloc:
            raise web.HTTPNotFound()
        return session, origin

    async def exchange(self, request):
        session, _ = self.request_session(request)
        if self.public and session == self.pilot_session() and not self.public_pilot_allowed(session):
            raise web.HTTPNotFound()
        if request.headers.get("Origin") != self.dashboard:
            raise web.HTTPForbidden()
        fields = await request.post()
        token = fields.get("ticket")
        if not isinstance(token, str) or len(token) != 43:
            raise web.HTTPForbidden()
        lease = secrets.token_urlsafe(32)
        async with await self.connect() as conn:
            row = await (await conn.execute("SELECT t.session_id,t.login_hash " + VALID +
                                           " AND t.session_id=%s FOR UPDATE OF t", (digest(token), "ticket", session))).fetchone()
            if not row:
                raise web.HTTPForbidden()
            await conn.execute("DELETE FROM browser_grants WHERE token_hash=%s", (digest(token),))
            await conn.execute("""INSERT INTO browser_grants
               VALUES (%s,%s,%s,'lease',clock_timestamp()+interval '15 minutes')""",
               (digest(lease), row["session_id"], row["login_hash"]))
        path = f'/s/{row["session_id"]}/'
        response = web.Response(status=303, headers={"Location": path, "Cache-Control": "no-store"})
        response.set_cookie("__Secure-pcg-stream" if self.single_origin else COOKIE, lease,
                            secure=True, httponly=True, samesite="Strict",
                            path=path if self.single_origin else "/")
        return response

    async def authorize(self, grant, session, socket=None, *, claim=False):
        async with await self.connect() as conn:
            row = await (await conn.execute("SELECT s.id,b.socket_id " + VALID +
                " AND s.id=%s FOR UPDATE OF s,b", (grant, "lease", session))).fetchone()
            if not row or (socket is not None and not claim and row["socket_id"] != socket):
                return False
            if socket is not None:
                await conn.execute("""UPDATE browser_streams SET socket_id=%s,last_seen=clock_timestamp()
                    WHERE session_id=%s""", (socket, session))
                await conn.execute("""UPDATE browser_grants SET expires_at=clock_timestamp()+interval '15 minutes'
                    WHERE token_hash=%s""", (grant,))
                await conn.execute("""WITH r AS (
                      UPDATE sessions SET state='READY',disconnect_deadline=NULL
                      WHERE id=%s AND state='DISCONNECTED' RETURNING id)
                      INSERT INTO events(session_id,state) SELECT id,'READY' FROM r""", (session,))
            return True

    def upstream(self, session):
        path = self.sockets / f"{session}.sock"
        try:
            if stat.S_ISSOCK(path.lstat().st_mode):
                return path
        except FileNotFoundError:
            pass
        raise web.HTTPServiceUnavailable(text="Desktop indisponibil")

    async def qa_uses_direct_media(self, session):
        async with await self.connect() as conn:
            return await (await conn.execute("""SELECT 1 FROM sessions
                WHERE id=%s AND rig IN ('rig1','rig2','rig3','rig4') AND qa_entitlement_account IS NOT NULL
                AND start_request_payload->>'qa_transport'='webrtc'""", (session,))).fetchone() is not None

    async def transport_upstream(self, session, transport):
        try:
            return self.upstream(session)
        except web.HTTPServiceUnavailable:
            pass
        async with await self.connect() as conn:
            row = await (await conn.execute("""SELECT s.rig FROM sessions s
                JOIN browser_streams b ON b.session_id=s.id
                WHERE s.id=%s AND s.state IN ('READY','DISCONNECTED') AND b.transport=%s""",
                (session, transport))).fetchone()
        allowed = {"rig1", "rig3", "rig4"} if transport == "webrtc" else scheduling.parallel_rigs()
        if not row or row["rig"] == "rig2" or row["rig"] not in allowed:
            raise web.HTTPServiceUnavailable(text="Desktop indisponibil")
        entry = self.remote_relays.get(session)
        if not entry:
            directory = TemporaryDirectory(prefix="relay.", dir=self.sockets)
            task = asyncio.create_task(serve(directory.name, str(session), row["rig"]))
            entry = self.remote_relays[session] = (directory, task)
        directory, task = entry
        path = Path(directory.name) / f"{session}.sock"
        for _ in range(30):
            if path.is_socket():
                return path
            if task.done():
                break
            await asyncio.sleep(.1)
        raise web.HTTPServiceUnavailable(text="Relay de streaming indisponibil")

    async def close_remote_relays(self, *, all_sessions=False):
        if not self.remote_relays:
            return
        if all_sessions:
            expired = tuple(self.remote_relays)
        else:
            async with await self.connect() as conn:
                rows = await (await conn.execute("""SELECT id FROM sessions
                    WHERE id=ANY(%s) AND state IN ('READY','DISCONNECTED')""",
                    (list(self.remote_relays),))).fetchall()
            expired = self.remote_relays.keys() - {row["id"] for row in rows}
        for session in expired:
            directory, task = self.remote_relays.pop(session)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            directory.cleanup()

    async def proxy(self, request):
        session, expected_origin = self.request_session(request)
        cookie = request.cookies.get("__Secure-pcg-stream" if self.single_origin else COOKIE, "")
        origin = request.headers.get("Origin")
        if len(cookie) != 43 or (origin and origin != expected_origin):
            raise web.HTTPForbidden()
        grant = digest(cookie)
        if not await self.authorize(grant, session):
            raise web.HTTPForbidden()
        websocket = web.WebSocketResponse(max_msg_size=MAX_FRAME, heartbeat=25, compress=False)
        upgrade = websocket.can_prepare(request)
        tail = request.match_info["tail"].rstrip("/")
        legacy_pilot = session == self.pilot_session()
        pilot = legacy_pilot or await self.uses_webrtc(session)
        if legacy_pilot and self.public and not self.public_pilot_allowed(session):
            raise web.HTTPNotFound()
        transport_path = "api/webrtc/signaling" if pilot else "api/websockets"
        if upgrade.ok and (origin != expected_origin or tail != transport_path):
            raise web.HTTPForbidden()
        if request.method not in {"GET", "HEAD"}:
            raise web.HTTPMethodNotAllowed(request.method, ["GET", "HEAD"])
        if self.single_origin and not upgrade.ok:
            if pilot and tail == "api/status":
                return web.json_response({"mode": "webrtc", "current_mode": "webrtc",
                    "available_modes": ["webrtc"], "enable_dual_mode": False,
                    "ui_layout": "default", "ui_layout_allowed": ["default"]})
            if pilot and tail == "api/turn":
                return web.json_response({"iceServers": []})
            if pilot and tail == "api/webrtc/signaling":
                return web.Response(status=204)
            return self.local_client(request, pilot=pilot, qa_tuning=pilot and not tail and
                                     await self.qa_uses_direct_media(session))
        url = URL("http://localhost" + request.rel_url.raw_path_qs, encoded=True)
        if pilot or scheduling.parallel_rigs():
            path = await self.transport_upstream(session, "webrtc" if pilot else "websocket")
        else:
            path = self.upstream(session)
        timeout = ClientTimeout(total=None, sock_connect=3, sock_read=None if upgrade.ok else 15)
        # The public browser origin was checked above. Only the trusted gateway
        # supplies the host and origin expected by the existing guest stream.
        upstream_origin = self.guest_origin.geturl() if self.guest_origin else expected_origin
        if scheduling.parallel_rigs():
            async with await self.connect() as conn:
                assignment = await (await conn.execute("SELECT rig FROM sessions WHERE id=%s", (session,))).fetchone()
            if assignment and assignment["rig"] in scheduling.parallel_rigs() and (
                not pilot or await self.qa_uses_direct_media(session)):
                upstream_origin = "https://localhost"
        headers = {"Host": secure_origin(upstream_origin).netloc}
        async with ClientSession(connector=UnixConnector(path=str(path)), timeout=timeout,
                                 cookie_jar=DummyCookieJar()) as client:
            try:
                if upgrade.ok:
                    async with client.ws_connect(url, headers=headers, origin=upstream_origin,
                                                 max_msg_size=MAX_FRAME, heartbeat=25) as upstream:
                        return await self.bridge(request, websocket, upstream, grant, session)
                async with client.request(request.method, url, headers=headers, allow_redirects=False) as src:
                    if 300 <= src.status < 400:
                        raise web.HTTPBadGateway(text="Unexpected upstream redirect")
                    outgoing = web.StreamResponse(status=src.status, headers={
                       "Content-Type": src.headers.get("Content-Type", "application/octet-stream"),
                       "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                       "X-Content-Type-Options": "nosniff",
                       "Content-Security-Policy": CSP.format(dashboard=self.dashboard),
                    })
                    await outgoing.prepare(request)
                    async for block in src.content.iter_chunked(65536):
                        await outgoing.write(block)
                    await outgoing.write_eof()
                    return outgoing
            except (ClientError, TimeoutError) as exc:
                raise web.HTTPBadGateway(text="Transport indisponibil") from exc

    def local_client(self, request, *, pilot=False, qa_tuning=False):
        tail = request.match_info["tail"]
        if tail.rstrip("/") == "api/websockets":
            return web.Response(status=204)
        if tail == "api/health":
            return web.Response(text="OK")
        if tail == "api/status":
            return web.json_response({"mode": "websockets", "current_mode": "websockets",
                                      "available_modes": ["websockets"], "enable_dual_mode": False,
                                      "ui_layout": "default", "ui_layout_allowed": ["default"]})
        if tail.startswith("api/"):
            raise web.HTTPNotFound()
        path = (self.assets / (tail or "index.html")).resolve()
        if not path.is_relative_to(self.assets) or not path.is_file() or path.suffix == ".py":
            raise web.HTTPNotFound()
        policy = (CSP.format(dashboard=self.dashboard) + "; default-src 'self'; script-src 'self' 'wasm-unsafe-eval'"
                  + self.script_hashes + "; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:;"
                  + f" connect-src 'self' wss://{self.site.netloc}; worker-src 'self' blob:; media-src 'self' blob:")
        headers = {"Content-Security-Policy": policy, "Cache-Control": "no-store",
                   "X-Content-Type-Options": "nosniff"}
        if pilot and path == self.assets / "index.html":
            bridge = "/static/webrtc-pilot.js?v=qa-pacing-5"
            if qa_tuning:
                bridge += "&amp;qa=1"
            index = path.read_text().replace("<head>", f'<head><script src="{bridge}"></script>', 1)
            return web.Response(text=index, content_type="text/html", headers=headers)
        if pilot and path == self.assets / "selkies-core.js":
            module = path.read_bytes()
            decision = b"function Fi(){"
            if module.count(decision) != 1:
                raise web.HTTPServiceUnavailable(text="Build Selkies neverificat pentru pilot")
            module = module.replace(decision, decision + b'return "webrtc";')
            return web.Response(body=module, content_type="text/javascript", headers=headers)
        return web.FileResponse(path, headers=headers)

    async def dashboard_proxy(self, request):
        worker_request = (not self.public and
                          request.path in {f"/internal/rig-worker/{rig}" for rig in
                                           {"rig1", "rig3", "rig4"} | set(scheduling.parallel_rigs())})
        save_request = (not self.public and request.path == "/internal/game-save"
                        and request.method in {"GET", "POST"}
                        and os.environ.get("PCG_WINDOWS_CUSTOMER_STREAM") == "1")
        if os.environ.get("PCG_WINDOWS_CONTROL_ORIGIN") == "1" and not (
                save_request or worker_request):
            raise web.HTTPNotFound()
        if (request.path == "/internal" or request.path.startswith("/internal/")) and not (worker_request or save_request):
            raise web.HTTPNotFound()
        if request.host != self.site.netloc:
            raise web.HTTPNotFound()
        developer_admin = (request.path == "/api/admin/developer"
                           or request.path.startswith("/api/admin/developer/"))
        if self.public and (request.path == "/api/admin" or request.path.startswith("/api/admin/")) \
                and not developer_admin:
            raise web.HTTPNotFound()
        url = URL(f"http://127.0.0.1:{self.dashboard_port}" + request.rel_url.raw_path_qs, encoded=True)
        headers = {k: v for k, v in request.headers.items()
                   if k.lower() in {"cookie", "content-type", "origin", "accept"}}
        if request.path == "/api/webhooks/revolut":
            for name in ("Revolut-Signature", "Revolut-Request-Timestamp"):
                if name in request.headers:
                    headers[name] = request.headers[name]
            request = request.clone(client_max_size=16384)
        if ((request.path in ("/api/commerce/otp/send", "/api/sessions",
                              "/api/admin/developer/prepare")
             and request.method == "POST")
                or (request.path == "/api/windows-ipv4/prove" and request.method == "GET")):
            peer = request.remote or ""
            forwarded = request.headers.get("X-PCG-Client-IP")
            if self.origin == "https://cloudgaming.ro" and self.public and forwarded and peer == "127.0.0.1":
                from ipaddress import ip_address
                try:
                    peer = str(ip_address(forwarded))
                except ValueError:
                    raise web.HTTPBadRequest() from None
            headers["X-PCG-Gateway-Peer"] = peer
        if worker_request or save_request:
            authorization = request.headers.get("Authorization", "")
            if not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", authorization):
                raise web.HTTPForbidden()
            headers["Authorization"] = authorization
            request = request.clone(client_max_size=MAX_UPLOAD + 8192)
        if worker_request:
            expected = os.environ.get(f"PCG_{request.path.rsplit('/', 1)[1].upper()}_TOKEN_SHA256", "")
            if not secrets.compare_digest(expected, digest(authorization[7:])):
                raise web.HTTPForbidden()
        async with ClientSession(timeout=ClientTimeout(total=15), cookie_jar=DummyCookieJar()) as client:
            try:
                async with client.request(request.method, url, headers=headers, data=await request.read(),
                                          allow_redirects=False) as src:
                    response = web.Response(status=src.status, body=await src.read(), headers={
                        "Content-Type": src.headers.get("Content-Type", "application/octet-stream"),
                        "Cache-Control": src.headers.get("Cache-Control", "no-store"),
                    })
                    if (request.path == "/api/windows-ipv4/prove"
                            and src.headers.get("Access-Control-Allow-Origin") == "https://cloudgaming.ro"):
                        response.headers["Access-Control-Allow-Origin"] = "https://cloudgaming.ro"
                    if worker_request and "X-PCG-Save-Parent" in src.headers:
                        response.headers["X-PCG-Save-Parent"] = src.headers["X-PCG-Save-Parent"]
                    if request.path.startswith("/api/commerce/orders/"):
                        for name in ("Content-Disposition", "X-Content-Type-Options"):
                            if name in src.headers:
                                response.headers[name] = src.headers[name]
                    for value in src.headers.getall("Set-Cookie", []):
                        response.headers.add("Set-Cookie", value)
                    if "Location" in src.headers:
                        response.headers["Location"] = src.headers["Location"]
                    return response
            except (ClientError, TimeoutError) as exc:
                raise web.HTTPBadGateway() from exc

    async def bridge(self, request, browser, upstream, grant, session):
        socket = uuid4()
        if not await self.authorize(grant, session, socket, claim=True):
            raise web.HTTPForbidden()
        await browser.prepare(request)

        async def relay(source, destination):
            async for message in source:
                if message.type == WSMsgType.BINARY:
                    await destination.send_bytes(message.data)
                elif message.type == WSMsgType.TEXT:
                    await destination.send_str(message.data)
                else:
                    break

        async def monitor():
            while True:
                await asyncio.sleep(5)
                if not await self.authorize(grant, session, socket):
                    if await self.uses_webrtc(session):
                        async with await self.connect() as conn:
                            await conn.execute("""WITH revoked AS (
                                UPDATE sessions s SET state='STOPPING',
                                   charge_until=least(clock_timestamp(), s.disconnect_deadline),
                                   reason='Acces WebRTC expirat sau revocat'
                                FROM browser_streams b
                                WHERE b.session_id=s.id AND b.socket_id=%s AND s.id=%s
                                  AND s.state IN ('READY','DISCONNECTED') RETURNING s.id
                            ) INSERT INTO events(session_id,state,detail)
                                SELECT id,'STOPPING','Acces WebRTC expirat sau revocat' FROM revoked""",
                                (socket, session))
                    return

        tasks = [asyncio.create_task(relay(browser, upstream)),
                 asyncio.create_task(relay(upstream, browser)), asyncio.create_task(monitor())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await browser.close(code=1001, message=b"Stream closed")
            # The reaper uses last_seen for the five-minute absolute grace.
            async with await self.connect() as conn:
                await conn.execute("""UPDATE browser_streams SET socket_id=NULL,last_seen=clock_timestamp()
                    WHERE session_id=%s AND socket_id=%s""", (session, socket))
        return browser

    def reap_once(self):
        with connect(self.dsn, row_factory=dict_row, connect_timeout=3) as conn:
            reap(conn)

    async def reap_context(self, _app):
        async def periodic():
            while True:
                try:
                    await asyncio.to_thread(self.reap_once)
                    await self.close_remote_relays()
                except Exception:
                    logging.exception("Browser session reconciliation failed")
                await asyncio.sleep(5)

        task = asyncio.create_task(periodic())
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await self.close_remote_relays(all_sessions=True)

    def app(self):
        app = web.Application(client_max_size=8192)
        app.cleanup_ctx.append(self.reap_context)
        app.router.add_post("/exchange/{session}", self.exchange)
        app.router.add_route("*", "/s/{session}/{tail:.*}", self.proxy)
        if self.single_origin:
            app.router.add_route("*", "/{tail:.*}", self.dashboard_proxy)
        return app


if __name__ == "__main__":
    gateway = Gateway(os.environ["DATABASE_URL"], os.environ["APP_ORIGIN"],
                      os.environ["STREAM_ORIGIN"], os.environ["STREAM_SOCKETS"], os.environ.get("SELKIES_ASSETS"),
                      dashboard_port=os.environ.get("PCG_DASHBOARD_PORT", "8875"),
                      guest_origin=os.environ.get("PCG_PRIVATE_GUEST_ORIGIN"),
                      public=os.environ.get("PCG_PUBLIC_GATEWAY") == "1")
    web.run_app(gateway.app(), host="127.0.0.1", port=int(os.environ.get("PCG_GATEWAY_PORT", "8874")), access_log=None)
