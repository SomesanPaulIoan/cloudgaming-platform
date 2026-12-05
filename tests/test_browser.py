import asyncio
import json
import os
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from aiohttp import ClientSession, DummyCookieJar, web
from aiohttp.test_utils import TestServer
from werkzeug.security import generate_password_hash

from app import app, db
from browser_sessions import reap, session_origin
from game_vault import PILOT_BUILDS, PILOT_GPU, PILOT_RIG
from stream_gateway import COOKIE, Gateway

DASH = "https://dashboard.example.test"
STREAM = "https://stream.example.test"
DSN = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(DSN, "requires test PostgreSQL")
class BrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, DATABASE_URL=DSN, APP_ORIGIN=DASH, STREAM_ORIGIN=STREAM,
                              PCG_BOOKINGS="1", PCG_WINDOWS_CUSTOMER_STREAM="1")
        self.env.start()
        self.addCleanup(self.env.stop)
        if self._testMethodName == "test_remote_gpu_stream_through_gateway":
            self.session = UUID(os.environ["PCG_TEST_REMOTE_STREAM_SESSION"])
        else:
            self.session = uuid4()
        self.origin = session_origin(STREAM, self.session)
        self.host = self.origin.removeprefix("https://")
        self.headers = {"Host": self.host, "Origin": self.origin}
        self.owner = app.test_client()
        self.other = app.test_client()
        password = "browser-test-password"
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            for client in (self.owner, self.other):
                name = "user-" + uuid4().hex
                account = conn.execute("INSERT INTO accounts(username,password,email,email_verified_at,access_status) VALUES (%s,%s,%s,now(),'APPROVED') RETURNING id",
                    (name, generate_password_hash(password), name + "@example.test")).fetchone()["id"]
                if client is self.owner:
                    self.account = account
                client.username = name
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,7200,'CREDIT','fixture',%s)""", (self.account, uuid4()))
        for client in (self.owner, self.other):
            result = client.post("/api/login", json={"email": client.username + "@example.test", "password": password},
                                 headers={"Origin": DASH})
            self.assertEqual(result.status_code, 200)
        with db() as conn:
            conn.execute("""INSERT INTO sessions(id,account_id,state,ready_at)
                VALUES (%s,%s,'READY',clock_timestamp())""", (self.session, self.account))
            conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (self.session,))

    async def test_hostinger_pilot_owner_and_logout(self):
        origin = "https://31.97.46.227"
        path = "/api/webrtc-test/play"
        with TemporaryDirectory() as directory, patch.dict(
            os.environ, APP_ORIGIN=origin, STREAM_ORIGIN=origin, STREAM_SOCKETS=directory,
            PCG_PUBLIC_WEBRTC_PILOT=str(self.session)
        ), patch("game_vault.PILOT_ACCOUNT", self.owner.username):
            marker = Path(directory) / "rig3-webrtc-pilot"
            marker.write_text(f"{self.session}\n")
            marker.chmod(0o600)
            request_file = Path(directory) / f"{self.session}.start"
            self.assertEqual(app.test_client().post(path, headers={"Origin": origin}).status_code, 401)
            self.assertEqual(self.other.post(path, headers={"Origin": origin}).status_code, 404)
            self.assertEqual(self.owner.post(path, headers={"Origin": DASH}).status_code, 403)
            self.assertFalse(request_file.exists())
            response = self.owner.post(path, headers={"Origin": origin})
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.json["id"], str(self.session))
            self.assertTrue(request_file.is_file())
            self.assertEqual(self.owner.post("/api/logout", headers={"Origin": origin}).status_code, 200)
            with db() as conn:
                row = conn.execute("SELECT state FROM sessions WHERE id=%s", (self.session,)).fetchone()
                self.assertEqual(row["state"], "STOPPING")

    async def test_owner_exchange_proxy_and_revocation(self):
        base = f"/api/sessions/{self.session}"
        self.assertEqual(self.other.get(f"/gaming/session/{self.session}").status_code, 404)
        self.assertEqual(self.other.post(base + "/ticket", headers={"Origin": DASH}).status_code, 404)
        ticket = self.owner.post(base + "/ticket", headers={"Origin": DASH}).json["ticket"]

        async def echo(request):
            self.assertNotIn("Cookie", request.headers)
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            async for message in ws:
                await ws.send_bytes(message.data)
            return ws

        async def index(request):
            return web.Response(text="test asset")

        with TemporaryDirectory() as directory:
            source = web.Application()
            source.router.add_get(f"/s/{self.session}/", index)
            source.router.add_get(f"/s/{self.session}/api/websockets", echo)
            runner = web.AppRunner(source)
            await runner.setup()
            await web.UnixSite(runner, f"{directory}/{self.session}.sock").start()
            async with TestServer(Gateway(DSN, DASH, STREAM, directory).app()) as server:
                async with ClientSession(cookie_jar=DummyCookieJar()) as client:
                    exchange = server.make_url(f"/exchange/{self.session}")
                    data = {"ticket": ticket}
                    rejected = await client.post(exchange, data=data,
                        headers={"Host": self.host, "Origin": STREAM}, allow_redirects=False)
                    self.assertEqual(rejected.status, 403)
                    response = await client.post(exchange, data=data,
                        headers={"Host": self.host, "Origin": DASH}, allow_redirects=False)
                    self.assertEqual(response.status, 303)
                    lease = response.cookies[COOKIE].value
                    self.assertTrue(response.cookies[COOKIE]["secure"])
                    replay = await client.post(exchange, data=data,
                        headers={"Host": self.host, "Origin": DASH}, allow_redirects=False)
                    self.assertEqual(replay.status, 403)
                    headers = {**self.headers, "Cookie": f"{COOKIE}={lease}"}
                    page = await client.get(server.make_url(f"/s/{self.session}/"), headers=headers)
                    self.assertEqual(await page.text(), "test asset")
                    url = server.make_url(f"/s/{self.session}/api/websockets")
                    async with client.ws_connect(url, headers=headers) as ws:
                        await ws.send_bytes(b"media")
                        self.assertEqual(await ws.receive_bytes(timeout=3), b"media")
                        self.assertEqual(self.owner.post(base + "/stop", headers={"Origin": DASH}).status_code, 200)
                        await ws.receive(timeout=8)
                    revoked = await client.get(server.make_url(f"/s/{self.session}/"), headers=headers)
                    self.assertEqual(revoked.status, 403)
            await runner.cleanup()

    @unittest.skipUnless(os.environ.get("PCG_TEST_REMOTE_STREAM_SESSION"), "requires a live Rig 3 GPU")
    async def test_remote_gpu_stream_through_gateway(self):
        from aiohttp import WSMsgType
        from stream_relay import serve

        path = f"/api/sessions/{self.session}"
        self.assertEqual(self.other.post(path + "/ticket", headers={"Origin": DASH}).status_code, 404)
        with patch.dict(os.environ, STREAM_ORIGIN=DASH):
            ticket = self.owner.post(path + "/ticket", headers={"Origin": DASH}).json["ticket"]
        origin = "https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net"
        with TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            (assets / "index.html").write_text("gateway probe")
            relay = asyncio.create_task(serve(directory, str(self.session), "rig3"))
            try:
                for _ in range(40):
                    if (Path(directory) / f"{self.session}.sock").is_socket():
                        break
                    if relay.done():
                        await relay
                    await asyncio.sleep(.1)
                gateway = Gateway(DSN, DASH, DASH, directory, assets, public=True, guest_origin=origin)
                async with TestServer(gateway.app()) as server:
                    async with ClientSession(cookie_jar=DummyCookieJar()) as client:
                        host = {"Host": "dashboard.example.test", "Origin": DASH}
                        response = await client.post(server.make_url(f"/exchange/{self.session}"),
                            data={"ticket": ticket}, headers=host, allow_redirects=False)
                        self.assertEqual(response.status, 303)
                        lease = response.cookies["__Secure-pcg-stream"].value
                        headers = {**host, "Cookie": "__Secure-pcg-stream=" + lease}
                        url = server.make_url(f"/s/{self.session}/api/websockets")
                        async with client.ws_connect(url, headers=headers) as ws:
                            await ws.send_str("SETTINGS," + json.dumps({
                                "displayId": "primary", "tabId": "gateway-hardware-probe",
                                "encoder": "h264enc", "initialClientWidth": 1920,
                                "initialClientHeight": 1080, "framerate": 60,
                            }))
                            await ws.send_str("START_VIDEO")
                            async with asyncio.timeout(20):
                                async for event in ws:
                                    if event.type == WSMsgType.BINARY and event.data[:1] == b"\x04":
                                        print(f"Authenticated gateway received {len(event.data)} remote video bytes")
                                        return
                            self.fail("No video frame arrived through the authenticated gateway")
            finally:
                relay.cancel()
                await asyncio.gather(relay, return_exceptions=True)

    async def test_worker_device_scope_uses_remote_library(self):
        from scripts.browser_worker_db import perform_on_device

        rig, gpu = "rig-" + uuid4().hex, "GPU-" + str(uuid4())
        app_id, build = next(iter(PILOT_BUILDS.items()))
        with db() as conn:
            conn.execute("UPDATE sessions SET rig=%s,gpu=%s,game_app_id=%s WHERE id=%s",
                         (rig, gpu, app_id, self.session))
            with self.assertRaises(LookupError):
                perform_on_device(conn, "rig2", gpu, "machine", [str(self.session)])
            with self.assertRaises(LookupError):
                perform_on_device(conn, rig, "GPU-" + str(uuid4()), "machine", [str(self.session)])
            with self.assertRaisesRegex(LookupError, "missing"):
                perform_on_device(conn, rig, gpu, "machine", [str(self.session)])
            conn.execute("""INSERT INTO game_library_builds(rig,app_id,build,physical_bytes,sha256,state)
                VALUES (%s,%s,%s,1,%s,'INSTALLED')""", (rig, app_id, build, "0" * 64))
            try:
                machine = perform_on_device(conn, rig, gpu, "machine", [str(self.session)])
                self.assertEqual((machine["game_app_id"], machine["game_build"]), (app_id, build))
            finally:
                conn.execute("DELETE FROM game_library_builds WHERE rig=%s AND app_id=%s AND build=%s", (rig, app_id, build))

    async def test_confirmed_remote_stream_selects_webrtc_per_session(self):
        from scripts.browser_worker_db import perform_on_device

        rig, gpu = "rig3", "GPU-" + str(uuid4())
        with db() as conn:
            conn.execute("UPDATE sessions SET rig=%s,gpu=%s,state='BOOTING_VM' WHERE id=%s",
                         (rig, gpu, self.session))
            with self.assertRaisesRegex(ValueError, "readiness"):
                perform_on_device(conn, rig, gpu, "webrtc-ready", [str(self.session)])
            with self.assertRaises(LookupError):
                perform_on_device(conn, "rig4", gpu, "webrtc-ready", [str(self.session)])
            self.assertEqual(conn.execute("SELECT transport FROM browser_streams WHERE session_id=%s",
                                          (self.session,)).fetchone()["transport"], "websocket")
            perform_on_device(conn, rig, gpu, "advance", [str(self.session), "PREPARING_STREAM"])
            perform_on_device(conn, rig, gpu, "webrtc-ready", [str(self.session)])
        with TemporaryDirectory() as directory:
            gateway = Gateway(DSN, DASH, STREAM, directory)
            self.assertTrue(await gateway.uses_webrtc(self.session))
            self.assertFalse(await gateway.uses_webrtc(uuid4()))

    async def test_remote_websocket_uses_only_ready_allowlisted_session(self):
        from scripts.browser_worker_db import perform_on_device

        rig, gpu = "rig4", "GPU-" + str(uuid4())
        sid = str(self.session)

        async def fake_relay(directory, session, worker_rig):
            self.assertEqual((session, worker_rig), (sid, rig))
            server = await asyncio.start_unix_server(lambda reader, writer: writer.close(),
                                                     path=str(Path(directory) / f"{session}.sock"))
            async with server:
                await server.serve_forever()

        with TemporaryDirectory() as directory:
            gateway = Gateway(DSN, DASH, STREAM, directory)
            with db() as conn:
                conn.execute("UPDATE sessions SET rig=%s,gpu=%s,state='PREPARING_STREAM' WHERE id=%s",
                             (rig, gpu, self.session))
            with patch.dict(os.environ, PCG_MULTI_VM_RIGS=rig), patch("stream_gateway.serve", fake_relay):
                with self.assertRaises(web.HTTPServiceUnavailable):
                    await gateway.transport_upstream(self.session, "websocket")
                with db() as conn:
                    with self.assertRaises(LookupError):
                        perform_on_device(conn, rig, "GPU-" + str(uuid4()), "websocket-ready", [sid])
                    perform_on_device(conn, rig, gpu, "websocket-ready", [sid])
                try:
                    self.assertTrue((await gateway.transport_upstream(self.session, "websocket")).is_socket())
                    with self.assertRaises(web.HTTPServiceUnavailable):
                        await gateway.transport_upstream(uuid4(), "websocket")
                finally:
                    await gateway.close_remote_relays(all_sessions=True)
            with self.assertRaises(web.HTTPServiceUnavailable):
                await gateway.transport_upstream(self.session, "websocket")

    async def test_internal_worker_auth_is_rig_scoped_and_disabled_on_public_origin(self):
        from app import digest

        path = "/internal/rig-worker/rig3"
        key = "a" * 43
        gpu = "GPU-" + str(uuid4())
        payload = {"gpu": gpu, "action": "advertise", "args": ["on"]}
        with db() as conn:
            slot = "test-" + uuid4().hex
            conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES ('rig3',%s,%s,'Test GPU')",
                         (gpu, slot))
        with patch.dict(os.environ, PCG_RIG3_TOKEN_SHA256=digest(key), PCG_PUBLIC_GATEWAY="0"):
            client = app.test_client()
            self.assertEqual(client.post(path, json=payload).status_code, 403)
            authorization = {"Authorization": f"Bearer {key}"}
            self.assertEqual(client.post(path, json={**payload, "gpu": "GPU-" + str(uuid4())},
                                         headers=authorization).status_code, 404)
            self.assertEqual(client.post(path, json=payload, headers=authorization).status_code, 200)
            with patch.dict(os.environ, PCG_PUBLIC_GATEWAY="1"):
                self.assertEqual(client.post(path, json=payload, headers=authorization).status_code, 404)
        with db() as conn:
            conn.execute("DELETE FROM browser_rigs WHERE rig='rig3' AND gpu=%s", (gpu,))
            conn.execute("DELETE FROM gpu_inventory WHERE rig='rig3' AND gpu=%s", (gpu,))

    async def test_windows_license_fault_is_quarantined_before_allocation(self):
        from app import digest

        path = "/internal/rig-worker/rig3"
        key = "b" * 43
        gpu = "GPU-" + str(uuid4())
        with db() as conn:
            conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model)
                VALUES ('rig3',%s,'0000:01:00.0','Test GPU')""", (gpu,))
        payload = {
            "gpu": gpu,
            "action": "windows-pending",
            "args": [],
            "apps": [3240220],
            "health": {
                "ok": False,
                "code": "WINDOWS_LICENSE_EVALUATION",
                "edition": "Windows Enterprise Evaluation",
                "status": 5,
                "grace_minutes": 0,
            },
        }
        try:
            with patch.dict(os.environ, PCG_RIG3_TOKEN_SHA256=digest(key),
                            PCG_PUBLIC_GATEWAY="0", PCG_WINDOWS_CUSTOMER_STREAM="1"):
                response = app.test_client().post(
                    path, json=payload, headers={"Authorization": f"Bearer {key}"})
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.json)
            with db() as conn:
                slot = conn.execute("""SELECT state,detail FROM windows_catalog_slots
                    WHERE rig='rig3' AND gpu=%s""", (gpu,)).fetchone()
                worker = conn.execute("""SELECT available FROM browser_rigs
                    WHERE rig='rig3' AND gpu=%s""", (gpu,)).fetchone()
            self.assertEqual((slot["state"], slot["detail"]),
                             ("fault", "WINDOWS_LICENSE_EVALUATION"))
            self.assertFalse(worker["available"])
        finally:
            with db() as conn:
                conn.execute("DELETE FROM windows_catalog_slots WHERE rig='rig3' AND gpu=%s", (gpu,))
                conn.execute("DELETE FROM browser_rigs WHERE rig='rig3' AND gpu=%s", (gpu,))
                conn.execute("DELETE FROM gpu_inventory WHERE rig='rig3' AND gpu=%s", (gpu,))

    async def test_unactivated_windows_pro_stays_operational(self):
        from app import digest

        path = "/internal/rig-worker/rig3"
        key = "c" * 43
        gpu = "GPU-" + str(uuid4())
        with db() as conn:
            conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model)
                VALUES ('rig3',%s,'0000:01:00.0','Test GPU')""", (gpu,))
        payload = {
            "gpu": gpu,
            "action": "windows-pending",
            "args": [],
            "apps": [3240220],
            "health": {
                "ok": True,
                "code": "WINDOWS_LICENSE_INACTIVE",
                "edition": "Windows(R), Professional edition",
                "status": 5,
                "grace_minutes": 0,
                "licensed": False,
                "activation_required": True,
            },
        }
        try:
            with patch.dict(os.environ, PCG_RIG3_TOKEN_SHA256=digest(key),
                            PCG_PUBLIC_GATEWAY="0", PCG_WINDOWS_CUSTOMER_STREAM="1"):
                response = app.test_client().post(
                    path, json=payload, headers={"Authorization": f"Bearer {key}"})
            self.assertEqual(response.status_code, 200)
            with db() as conn:
                slot = conn.execute("""SELECT state,detail,windows_licensed,license_code
                    FROM windows_catalog_slots WHERE rig='rig3' AND gpu=%s""",
                    (gpu,)).fetchone()
                worker = conn.execute("""SELECT available FROM browser_rigs
                    WHERE rig='rig3' AND gpu=%s""", (gpu,)).fetchone()
            self.assertEqual((slot["state"], slot["detail"]), ("idle", None))
            self.assertFalse(slot["windows_licensed"])
            self.assertEqual(slot["license_code"], "WINDOWS_LICENSE_INACTIVE")
            self.assertTrue(worker["available"])
        finally:
            with db() as conn:
                conn.execute("DELETE FROM windows_catalog_slots WHERE rig='rig3' AND gpu=%s", (gpu,))
                conn.execute("DELETE FROM browser_rigs WHERE rig='rig3' AND gpu=%s", (gpu,))
                conn.execute("DELETE FROM gpu_inventory WHERE rig='rig3' AND gpu=%s", (gpu,))

    async def test_worker_uses_the_assigned_account_for_personal_disk(self):
        from scripts.browser_worker_db import RIG, perform

        GPU = PILOT_GPU

        with db() as conn:
            with self.assertRaises(LookupError):
                perform(conn, "machine", [str(self.session)])
            conn.execute("UPDATE sessions SET rig=%s,gpu=%s WHERE id=%s",
                         (RIG, GPU, self.session))
            self.assertEqual(perform(conn, "machine", [str(self.session)]),
                             {"account_id": self.account, "compute_profile": "standard"})
            conn.execute("UPDATE sessions SET rig=NULL,gpu=NULL WHERE id=%s", (self.session,))

    async def test_download_hold_extends_disconnect_without_extending_paid_time(self):
        with db() as conn:
            conn.execute("""UPDATE sessions SET ready_at=now()-interval '10 minutes',
                download_hold_until=now()+interval '24 hours' WHERE id=%s""", (self.session,))
            reap(conn)
            row = conn.execute("""SELECT state, disconnect_deadline=download_hold_until AS extended
                FROM sessions WHERE id=%s""", (self.session,)).fetchone()
            self.assertEqual(row, {"state": "DISCONNECTED", "extended": True})
            conn.execute("UPDATE sessions SET ready_at=now()-interval '3 hours' WHERE id=%s", (self.session,))
            reap(conn)
            self.assertEqual(conn.execute("SELECT state FROM sessions WHERE id=%s",
                                          (self.session,)).fetchone()["state"], "STOPPING")

    async def test_library_reserves_legacy_gpu_for_an_approved_account_with_time(self):
        with db() as conn:
            conn.execute("UPDATE sessions SET state='COMPLETED' WHERE id=%s", (self.session,))
            conn.execute("""INSERT INTO game_library_builds (rig,app_id,build,physical_bytes,sha256,state)
                VALUES (%s,271590,%s,1,'fixture','INSTALLED') ON CONFLICT DO NOTHING""",
                (PILOT_RIG, PILOT_BUILDS[271590]))
            conn.execute("""INSERT INTO browser_rigs(rig,gpu,available,heartbeat) VALUES (%s,%s,true,now())
                ON CONFLICT (rig,gpu) DO UPDATE SET available=true,heartbeat=now()""",
                (PILOT_RIG, PILOT_GPU))
            conn.execute("""INSERT INTO windows_catalog_slots(rig,gpu,state,apps,last_seen)
                VALUES (%s,%s,'idle',ARRAY[271590],clock_timestamp())
                ON CONFLICT (rig,gpu) DO UPDATE SET state='idle',apps=excluded.apps,
                    last_seen=clock_timestamp()""", (PILOT_RIG, PILOT_GPU))
            data = {"game_app_id": 271590, "rig": PILOT_RIG, "gpu": PILOT_GPU,
                    "duration_seconds": 1800, "request_id": str(uuid4())}
            with patch("app.db", return_value=nullcontext(conn)):
                peer_headers = {"Origin": DASH, "X-PCG-Gateway-Peer": "8.8.8.8"}
                conn.execute("INSERT INTO account_access_requests(account_id,message) VALUES (%s,'QA')",
                             (self.account,))
                self.assertEqual(self.owner.get("/api/profile").status_code, 200)
                conn.execute("UPDATE account_access_requests SET approved_at=now() WHERE account_id=%s",
                             (self.account,))
                self.assertTrue(self.owner.get("/api/profile").json["game_access"])
                self.assertEqual(self.other.post("/api/sessions", json=data, headers={"Origin": DASH}).status_code, 409)
                other_gpu = "GPU-" + str(uuid4())
                conn.execute("INSERT INTO browser_rigs(rig,gpu,available,heartbeat) VALUES (%s,%s,true,now())",
                             ("rig999999", other_gpu))
                wrong_rig = self.owner.post("/api/sessions", json={**data, "rig": "rig999999", "gpu": other_gpu},
                                            headers=peer_headers)
                self.assertEqual(wrong_rig.status_code, 409)
                builds = self.owner.get("/api/game-library").json
                self.assertIn(PILOT_GPU, next(build for build in builds if build["app_id"] == 271590)["gpus"])
                conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model,boot_vga)
                    VALUES (%s,%s,'0000:65:00.0','NVIDIA GeForce RTX 4080 SUPER',true)
                    ON CONFLICT (rig,gpu) DO UPDATE SET boot_vga=true""", (PILOT_RIG, PILOT_GPU))
                blocked = self.owner.post("/api/sessions", json=data, headers=peer_headers)
                self.assertEqual(blocked.status_code, 503, blocked.json)
                conn.execute("""UPDATE browser_rigs SET boot_passthrough_validated=true
                    WHERE rig=%s AND gpu=%s""", (PILOT_RIG, PILOT_GPU))
                result = self.owner.post("/api/sessions", json=data, headers=peer_headers)
                self.assertEqual(result.status_code, 202, result.json)
                row = conn.execute("SELECT game_app_id,gpu FROM sessions WHERE id=%s", (result.json["id"],)).fetchone()
                self.assertEqual(row, {"game_app_id": 271590, "gpu": PILOT_GPU})
            conn.rollback()

    async def test_disconnect_grace_and_expiration(self):
        with db() as conn:
            conn.execute("UPDATE sessions SET ready_at=now()-interval '40 seconds' WHERE id=%s",
                         (self.session,))
            reap(conn)
            row = conn.execute("SELECT state,disconnect_deadline FROM sessions WHERE id=%s",
                               (self.session,)).fetchone()
            self.assertEqual(row["state"], "DISCONNECTED")
            self.assertIsNotNone(row["disconnect_deadline"])
            conn.execute("UPDATE sessions SET disconnect_deadline=now()-interval '1 second' WHERE id=%s",
                         (self.session,))
            reap(conn)
            row = conn.execute("SELECT state,charge_until=disconnect_deadline AS fixed FROM sessions WHERE id=%s",
                               (self.session,)).fetchone()
            self.assertEqual(row, {"state": "STOPPING", "fixed": True})

    async def test_reserve_claim_and_readiness_gates(self):
        from browser_rig import advance, announce, claim
        from browser_sessions import reserve

        with db() as conn:
            conn.execute("UPDATE browser_rigs SET available=false")
            rig = "test-" + uuid4().hex
            gpu = "GPU-" + str(uuid4())
            owner, other = (conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'fixture') RETURNING id",
                            ("fixture-" + uuid4().hex,)).fetchone()["id"] for _ in range(2))
            new_session = uuid4()
            self.assertFalse(reserve(conn, new_session, owner))
            announce(conn, rig, gpu, available=True)
            self.assertFalse(reserve(conn, new_session, owner, performance=True))
            announce(conn, rig, gpu, available=True, performance_enabled=True)
            self.assertTrue(reserve(conn, new_session, owner, performance=True))
            second_gpu = "GPU-" + str(uuid4())
            announce(conn, rig, second_gpu, available=True)
            self.assertFalse(reserve(conn, uuid4(), other, rig=rig, gpu=second_gpu))
            boot = "GPU-" + str(uuid4())
            announce(conn, "rig987654", boot, available=True)
            conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model,boot_vga)
                         VALUES ('rig987654',%s,'0000:65:00.0','Boot GPU',true)""", (boot,))
            self.assertFalse(reserve(conn, uuid4(), other, rig="rig987654", gpu=boot))
            self.assertEqual(claim(conn, rig, gpu)["state"], "ALLOCATING")
            self.assertIsNone(claim(conn, rig, gpu))
            with self.assertRaises(ValueError):
                advance(conn, rig, gpu, new_session, "READY", stream_ready=True)
            for state in ("STOPPING_MINER", "PREPARING_GPU", "CREATING_VM", "BOOTING_VM", "PREPARING_STREAM"):
                advance(conn, rig, gpu, new_session, state)
            with self.assertRaises(ValueError):
                advance(conn, rig, gpu, new_session, "READY")
            self.assertEqual(advance(conn, rig, gpu, new_session, "READY", stream_ready=True)["state"], "READY")
            conn.rollback()

    async def test_same_origin_uses_only_trusted_assets(self):
        with patch.dict(os.environ, STREAM_ORIGIN=DASH):
            ticket = self.owner.post(f"/api/sessions/{self.session}/ticket",
                                     headers={"Origin": DASH}).json["ticket"]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            assets = root / "assets"
            assets.mkdir()
            (assets / "index.html").write_text("<script>window.ready=true</script>trusted")
            (root / "private.txt").write_text("must stay private")
            gateway = Gateway(DSN, DASH, DASH, directory, assets)
            async with TestServer(gateway.app()) as server:
                async with ClientSession(cookie_jar=DummyCookieJar()) as client:
                    response = await client.post(server.make_url(f"/exchange/{self.session}"),
                        data={"ticket": ticket}, headers={"Host": "dashboard.example.test", "Origin": DASH},
                        allow_redirects=False)
                    self.assertEqual(response.status, 303)
                    cookie = response.cookies["__Secure-pcg-stream"]
                    self.assertEqual(cookie["path"], f"/s/{self.session}/")
                    headers = {"Host": "dashboard.example.test", "Cookie": "__Secure-pcg-stream=" + cookie.value}
                    page = await client.get(server.make_url(f"/s/{self.session}/"), headers=headers)
                    self.assertTrue((await page.text()).endswith("trusted"))
                    self.assertIn("sha256-", page.headers["Content-Security-Policy"])
                    api = await client.get(server.make_url(f"/s/{self.session}/api/files/private.txt"),
                                           headers=headers)
                    self.assertEqual(api.status, 404)

    async def test_public_gateway_keeps_admin_private_and_uses_private_guest_origin(self):
        with patch.dict(os.environ, STREAM_ORIGIN=DASH):
            ticket = self.owner.post(f"/api/sessions/{self.session}/ticket",
                                     headers={"Origin": DASH}).json["ticket"]
        guest_origin = "https://guest.internal.example"
        with TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            (assets / "index.html").write_text("trusted")

            async def echo(request):
                self.assertEqual(request.headers.get("Origin"), guest_origin)
                self.assertEqual(request.host, "guest.internal.example")
                ws = web.WebSocketResponse()
                await ws.prepare(request)
                await ws.send_bytes(b"media")
                await ws.close()
                return ws

            source = web.Application()
            source.router.add_get(f"/s/{self.session}/api/websockets", echo)
            runner = web.AppRunner(source)
            await runner.setup()
            self.addAsyncCleanup(runner.cleanup)
            await web.UnixSite(runner, f"{directory}/{self.session}.sock").start()
            gateway = Gateway(DSN, DASH, DASH, directory, assets,
                              public=True, guest_origin=guest_origin)
            async with TestServer(gateway.app()) as server:
                async with ClientSession(cookie_jar=DummyCookieJar()) as client:
                    host = {"Host": "dashboard.example.test"}
                    reply = await client.get(server.make_url("/api/admin/overview"), headers=host)
                    self.assertEqual(reply.status, 404)
                    exchange = await client.post(server.make_url(f"/exchange/{self.session}"),
                        data={"ticket": ticket}, headers={**host, "Origin": DASH}, allow_redirects=False)
                    self.assertEqual(exchange.status, 303)
                    lease = exchange.cookies["__Secure-pcg-stream"].value
                    headers = {**host, "Origin": DASH, "Cookie": "__Secure-pcg-stream=" + lease}
                    url = server.make_url(f"/s/{self.session}/api/websockets")
                    async with client.ws_connect(url, headers=headers) as ws:
                        self.assertEqual(await ws.receive_bytes(timeout=3), b"media")

    async def test_wallet_package_extends_ready_session_without_replacing_it(self):
        path = f"/api/sessions/{self.session}"
        page = self.owner.get(f"/gaming/session/{self.session}")
        self.assertIn(b'id="extend"', page.data)
        for hours in (2, 10, 50, 100):
            self.assertIn(f'data-hours="{hours}"'.encode(), page.data)
        before = self.owner.get(path).json["remaining"]
        package = {"hours": 2, "request_id": str(uuid4())}
        for _ in range(2):
            response = self.owner.post("/api/wallet/purchase", json=package, headers={"Origin": DASH})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["seconds"], 14400)
        status = self.owner.get(path).json
        self.assertEqual(status["state"], "READY")
        self.assertGreaterEqual(status["remaining"] - before, 7199)
        self.assertLessEqual(status["remaining"] - before, 7200)

    async def test_public_wallet_cap_and_login_throttle(self):
        headers = {"Origin": DASH}
        with patch.dict(os.environ, PCG_PUBLIC_GATEWAY="1"):
            path = "/api/wallet/purchase"
            package = {"hours": 10, "request_id": str(uuid4())}
            self.assertEqual(self.owner.post(path, json=package, headers=headers).status_code, 200)
            profile = self.owner.get("/api/profile").json
            self.assertEqual(profile["packages"], [2, 10])
            self.assertEqual(profile["free_package_remaining"], 0)
            self.assertEqual(self.owner.post(path, json=package, headers=headers).status_code, 200)
            self.assertEqual(self.owner.post(path, json={**package, "request_id": str(uuid4())},
                                             headers=headers).status_code, 429)
            client = app.test_client()
            credentials = {"email": "bad-" + uuid4().hex + "@example.test", "password": "incorrect-test-password"}
            for _ in range(8):
                self.assertEqual(client.post("/api/login", json=credentials, headers=headers).status_code, 401)
            # A fixed five-minute bucket can roll over during these requests.
            for _ in range(9):
                response = client.post("/api/login", json=credentials, headers=headers)
                if response.status_code == 429:
                    break
                self.assertEqual(response.status_code, 401)
            self.assertEqual(response.status_code, 429)

    async def test_idle_recovery_preserves_charge_cutoff(self):
        from scripts.browser_worker_db import RIG, perform

        GPU = PILOT_GPU

        with db() as conn:
            conn.execute("""UPDATE sessions SET rig=%s,gpu=%s,ready_at=now()-interval '5 minutes'
                WHERE id=%s""", (RIG, GPU, self.session))
            conn.execute("UPDATE browser_streams SET last_seen=now()-interval '4 minutes' WHERE session_id=%s",
                         (self.session,))
            self.assertEqual(perform(conn, "recover-idle", []), 1)
            recovered = conn.execute("SELECT state,billed FROM sessions WHERE id=%s",
                                     (self.session,)).fetchone()
            self.assertEqual(recovered, {"state": "FAILED", "billed": 60})
            self.assertEqual(perform(conn, "recover-idle", []), 0)

    async def test_live_catalog_capacity_and_cross_gpu_booking_deadline(self):
        from datetime import timedelta
        from browser_rig import announce

        rig = f"rig{uuid4().int % 900000 + 100000}"
        gpu, booked_gpu = ("GPU-" + str(uuid4()) for _ in range(2))
        app_id, build, booking = 2000000000, "9", uuid4()

        def cleanup():
            with db() as conn:
                conn.execute("UPDATE sessions SET state='COMPLETED',rig=NULL,gpu=NULL WHERE id=%s", (self.session,))
                conn.execute("DELETE FROM gpu_bookings WHERE id=%s", (booking,))
                conn.execute("DELETE FROM game_library_builds WHERE rig=%s", (rig,))
                conn.execute("DELETE FROM gpu_inventory WHERE rig=%s", (rig,))
                conn.execute("DELETE FROM browser_rigs WHERE rig=%s", (rig,))

        self.addCleanup(cleanup)
        with db() as conn:
            announce(conn, rig, gpu, available=True)
            announce(conn, rig, booked_gpu, available=False)
            conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES (%s,%s,'0000:02:00.0','Test GPU')", (rig, booked_gpu))
            conn.execute("""INSERT INTO game_library_builds(rig,app_id,build,physical_bytes,sha256,state)
                VALUES (%s,%s,%s,1,%s,'INSTALLED')""", (rig, app_id, build, 'a' * 64))
        guest = app.test_client()
        with patch("game_vault.PILOT_BUILDS", {app_id: build}):
            response = guest.get("/api/catalog-availability")
            self.assertEqual(response.json, {"available": True})
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            with db() as conn:
                conn.execute("""INSERT INTO gpu_bookings(id,account_id,rig,gpu,starts_at,ends_at)
                    VALUES (%s,%s,%s,%s,now()+interval '5 minutes',now()+interval '65 minutes')""",
                    (booking, self.account, rig, booked_gpu))
            self.assertEqual(guest.get("/api/catalog-availability").json, {"available": False})
            with db() as conn:
                conn.execute("""UPDATE gpu_bookings SET starts_at=now()+interval '30 minutes',
                    ends_at=now()+interval '90 minutes' WHERE id=%s""", (booking,))
            self.assertEqual(guest.get("/api/catalog-availability").json, {"available": True})
        with db() as conn:
            conn.execute("UPDATE sessions SET rig=%s,gpu=%s WHERE id=%s", (rig, gpu, self.session))
            row = conn.execute("""SELECT d.paid_until,b.starts_at FROM session_access_deadline d
                CROSS JOIN gpu_bookings b WHERE d.id=%s AND b.id=%s""", (self.session, booking)).fetchone()
        self.assertEqual(row["paid_until"], row["starts_at"] - timedelta(minutes=10))

    async def test_prepaid_booking_excludes_overlap_and_has_no_second_debit(self):
        from datetime import datetime, timedelta, timezone
        from browser_rig import announce
        from lifecycle import settle, transition

        rig, gpu = f"rig{uuid4().int % 900000 + 100000}", "GPU-" + str(uuid4())
        with db() as conn:
            conn.execute("UPDATE sessions SET state='COMPLETED' WHERE id=%s", (self.session,))
            announce(conn, rig, gpu, available=True)
            conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES (%s,%s,'0000:01:00.0','Test GPU')",
                         (rig, gpu))
        start_time = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(hours=2)
        booking = str(uuid4())
        data = dict(rig=rig, gpu=gpu, request_id=booking, starts_at=start_time.isoformat(),
                    ends_at=(start_time + timedelta(hours=1)).isoformat())
        headers = {"Origin": DASH}
        self.assertEqual(self.other.post("/api/bookings", json=data, headers=headers).status_code, 409)
        self.assertEqual(self.owner.post("/api/bookings", json=data, headers=headers).status_code, 201)
        self.assertEqual(self.owner.post("/api/bookings", json=data, headers=headers).status_code, 200)
        self.assertEqual(self.other.post("/api/bookings", json={**data, "request_id": str(uuid4())},
                                        headers=headers).status_code, 409)
        self.assertEqual(self.owner.get("/api/profile").json["seconds"], 3600)
        self.assertEqual(self.owner.post("/api/sessions", json={"booking_id": booking},
                                         headers=headers).status_code, 409)
        with db() as conn:
            conn.execute("""UPDATE gpu_bookings SET starts_at=now()-interval '1 minute',
                ends_at=now()+interval '59 minutes' WHERE id=%s""", (booking,))
            announce(conn, rig, gpu, available=True)
        rejected = self.owner.post("/api/sessions", json={"rig": rig, "gpu": gpu}, headers=headers)
        self.assertEqual(rejected.status_code, 503)
        self.assertEqual(self.other.post("/api/sessions", json={"booking_id": booking},
                                         headers=headers).status_code, 409)
        response = self.owner.post("/api/sessions", json={"booking_id": booking}, headers=headers)
        self.assertEqual(response.status_code, 202)
        session = response.json["id"]
        with db() as conn:
            conn.execute("UPDATE sessions SET state='READY',ready_at=now()-interval '10 seconds' WHERE id=%s", (session,))
        self.assertGreater(self.owner.get("/api/sessions/" + session).json["remaining"], 3500)
        with db() as conn:
            transition(conn, session, "STOPPING")
            transition(conn, session, "CLEANING")
            self.assertEqual(settle(conn, session, "COMPLETED", cleanup_confirmed=True), 0)
        self.assertEqual(self.owner.get("/api/profile").json["seconds"], 3600)
