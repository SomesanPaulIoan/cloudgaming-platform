import os
from dataclasses import replace
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

import windows_customer_stream as stream
import windows_ipv4_proof
from windows_media_exchange import WindowsMediaExchange
from app import app, digest
from browser_rig import claim
from lifecycle import transition
from staging_topology import RIG_SLOTS

DSN = os.environ.get("TEST_DATABASE_URL")
GPU = "GPU-1ec8e934-9f53-ad06-d20c-20b151963b46"
OFFER = "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"
ANSWER = OFFER + "a=candidate:1 1 UDP 2122260223 192.168.1.140 50000 typ host\r\n"


@skipUnless(DSN, "requires isolated PostgreSQL")
class CustomerStreamTests(TestCase):
    def test_standard_account_can_choose_a_configured_windows_seat(self):
        rig = "rig2"
        gpu = RIG_SLOTS[rig]["0000:01:00.0"].uuid
        other_gpu = RIG_SLOTS[rig]["0000:81:00.0"].uuid
        held_gpu = RIG_SLOTS[rig]["0000:82:00.0"].uuid
        origin = "https://dashboard.example.test"
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            conn.execute(Path("schema.sql").read_text())
            owner = conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'!') RETURNING id",
                                 (str(uuid4()),)).fetchone()["id"]
            conn.execute("INSERT INTO ledger(account_id,delta,kind,reason,request_id) VALUES (%s,1800,'CREDIT','fixture',%s)",
                         (owner, uuid4()))
            conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES (%s,%s,'0000:01:00.0','RTX 4090')",
                         (rig, gpu))
            conn.execute("""INSERT INTO windows_catalog_slots(rig,gpu,state,apps,last_seen)
                VALUES (%s,%s,'idle',ARRAY[3240220,730],clock_timestamp())""", (rig, gpu))
            secret = uuid4().hex
            conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '5 minutes')", (digest(secret), owner))
            client = app.test_client()
            client.set_cookie("__Host-pcg-auth", secret, domain="dashboard.example.test")
            data = {"game_app_id": 3240220, "duration_seconds": 1800, "request_id": str(uuid4())}
            with patch.dict(os.environ, APP_ORIGIN=origin, PCG_WINDOWS_CUSTOMER_STREAM="1",
                            PCG_WINDOWS_CUSTOMER_ACCOUNTS=str(owner), PCG_WINDOWS_CUSTOMER_RIG=rig,
                            PCG_WINDOWS_CUSTOMER_GPU=gpu), patch(
                                "app.db", side_effect=lambda: nullcontext(conn)):
                def start(payload):
                    return client.post("/api/sessions", base_url=origin,
                                       headers={"Origin": origin, "X-PCG-Gateway-Peer": "8.8.4.4"}, json=payload)

                self.assertEqual(start(dict(data, game_app_id=271590)).status_code, 403)
                self.assertEqual(start(dict(data, game_app_id=730)).status_code, 403)
                self.assertEqual(start(dict(data, windows_mode="setup")).status_code, 403)
                c2 = RIG_SLOTS[rig]["0000:c2:00.0"].uuid
                with conn.transaction(force_rollback=True), patch.dict(
                        os.environ, PCG_WINDOWS_CUSTOMER_GPUS=f"{gpu},{c2}", PCG_WINDOWS_CS2_BUILD="27045800",
                        PCG_WINDOWS_CS2_ACCOUNT=str(owner)):
                    conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES (%s,%s,'0000:c2:00.0','RTX 4090')",
                                 (rig, c2))
                    conn.execute("""INSERT INTO windows_catalog_slots(rig,gpu,state,apps,last_seen)
                        VALUES (%s,%s,'idle',ARRAY[3240220,730],clock_timestamp())""", (rig, c2))
                    library = client.get("/api/game-library", base_url=origin)
                    cs2 = next(game for game in library.json if game["app_id"] == 730)
                    self.assertEqual(cs2["gpus"], [gpu, c2])
                    self.assertEqual(start(dict(data, game_app_id=730, windows_mode="setup")).status_code, 403)
                    with conn.transaction(force_rollback=True):
                        non_c2 = start(dict(data, game_app_id=730, rig=rig, gpu=gpu))
                        self.assertEqual(non_c2.status_code, 202)
                        self.assertEqual(stream.pending(conn, rig, gpu)["app_id"], 730)
                    self.assertEqual(start(dict(data, game_app_id=730, rig=rig, gpu=c2)).status_code, 202)
                    self.assertEqual(stream.pending(conn, rig, c2)["app_id"], 730)
                    self.assertIsNone(stream.pending(conn, rig, gpu))
                held = replace(RIG_SLOTS[rig]["0000:82:00.0"], quarantine_reason="fixture")
                with patch.dict(os.environ, PCG_WINDOWS_CUSTOMER_GPUS=",".join((gpu, other_gpu, held_gpu))), \
                        patch.dict(RIG_SLOTS[rig], {"0000:82:00.0": held}):
                    with conn.transaction(force_rollback=True):
                        conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES (%s,%s,'0000:81:00.0','RTX 4090')",
                                     (rig, other_gpu))
                        conn.execute("""INSERT INTO windows_catalog_slots(rig,gpu,state,apps,last_seen)
                            VALUES (%s,%s,'idle',ARRAY[3240220,730],clock_timestamp())""",
                            (rig, other_gpu))
                        options = client.get("/api/scheduling/options?game=3240220", base_url=origin)
                        self.assertEqual({row["gpu"] for row in options.get_json()}, {gpu, other_gpu})
                        self.assertEqual(start(dict(data, rig=rig, gpu=held_gpu)).status_code, 400)
                        selected = start(dict(data, rig=rig, gpu=other_gpu))
                        self.assertEqual(selected.status_code, 202)
                        self.assertEqual(str(stream.pending(conn, rig, other_gpu)["id"]), selected.get_json()["id"])
                        self.assertIsNone(stream.pending(conn, rig, gpu))
                with patch.dict(os.environ, PCG_WINDOWS_PERSISTENT_ACCOUNT=str(owner)):
                    with conn.transaction(force_rollback=True):
                        setup = start(dict(data, windows_mode="setup"))
                        self.assertEqual(setup.status_code, 202)
                        self.assertTrue(stream.pending(conn, rig, gpu)["setup"])
                self.assertEqual(client.post("/api/sessions", base_url=origin, json=data,
                    headers={"Origin": origin, "X-PCG-Gateway-Peer": "8.8.4.4"},
                    environ_overrides={"REMOTE_ADDR": "198.51.100.40"}).status_code, 409)
                production_origin = windows_ipv4_proof.ORIGIN
                with conn.transaction(force_rollback=True), patch.dict(os.environ, APP_ORIGIN=production_origin), \
                        patch.object(windows_ipv4_proof, "_key", return_value=b"x" * 32):
                    pilot = app.test_client()
                    pilot.set_cookie("__Host-pcg-auth", secret, domain="cloudgaming.ro")
                    headers = {"Origin": production_origin}
                    missing_peer = pilot.post("/api/sessions", base_url=production_origin,
                                              headers=headers, json=data)
                    self.assertEqual(missing_peer.status_code, 409)
                    verified = app.test_client().get("/api/windows-ipv4/prove", base_url=production_origin,
                        query_string={"challenge": missing_peer.json["ipv4_challenge"]},
                        headers={**headers, "X-PCG-Gateway-Peer": "8.8.4.4"})
                    self.assertEqual(verified.status_code, 200)
                    self.assertEqual(verified.headers["Access-Control-Allow-Origin"], production_origin)
                    accepted = pilot.post("/api/sessions", base_url=production_origin, headers=headers,
                                          json={**data, "windows_ipv4_proof": verified.json["proof"]})
                    self.assertEqual(accepted.status_code, 202)
                    self.assertEqual(conn.execute(
                        "SELECT host(candidate_ipv4) AS peer FROM windows_customer_streams"
                    ).fetchone()["peer"], "8.8.4.4")
                first = start(data)
                self.assertEqual(first.status_code, 202)
                self.assertEqual(start(data).get_json(), first.get_json())
                self.assertIsNone(claim(conn, rig, gpu))
                self.assertEqual(str(stream.pending(conn, rig, gpu)["id"]), first.get_json()["id"])
                self.assertEqual(conn.execute("SELECT host(candidate_ipv4) AS peer FROM windows_customer_streams").fetchone()["peer"],
                                 "8.8.4.4")
            conn.rollback()

    def test_owned_offer_answer_ready_and_revoke(self):
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            conn.execute(Path("schema.sql").read_text())
            owner, other = (conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'!') RETURNING id",
                                         (str(uuid4()),)).fetchone()["id"] for _ in range(2))
            session = uuid4()
            conn.execute("INSERT INTO ledger(account_id,delta,kind,reason,request_id) VALUES (%s,1800,'CREDIT','fixture',%s)",
                         (owner, uuid4()))
            conn.execute("""INSERT INTO sessions (id,account_id,rig,gpu,state,game_app_id,protected_until)
                VALUES (%s,%s,'rig2',%s,'REQUESTED',3240220,now()+interval '10 minutes')""",
                (session, owner, GPU))
            conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))
            conn.execute("""INSERT INTO windows_customer_streams(session_id,candidate_ipv4,lan)
                VALUES (%s,'192.168.1.140',true)""", (session,))
            current_generation = 1

            def worker(operation, **kwargs):
                return stream.worker(conn, "rig2", GPU, str(session),
                                     {"operation": operation, "generation": current_generation, **kwargs})

            with self.assertRaises(LookupError):
                stream.browser(conn, session, other)
            with self.assertRaises(LookupError):
                stream.worker(conn, "rig3", GPU, str(session), {"operation": "poll", "generation": 1})
            self.assertIsNone(claim(conn, "rig2", GPU))
            self.assertIsNone(stream.pending(conn, "rig3", GPU))
            self.assertEqual(stream.pending(conn, "rig2", GPU), {
                "id": session, "generation": 1, "account_id": owner, "app_id": 3240220,
                "planned_seconds": None, "setup": False, "qa_pattern": False})
            self.assertEqual(worker("claim"), {})
            self.assertIsNone(stream.pending(conn, "rig2", GPU))
            for state in ("PREPARING_GPU", "CREATING_VM", "BOOTING_VM", "PREPARING_STREAM"):
                transition(conn, session, state)
            self.assertEqual(worker("select-phase", phase="auth"), {"generation": 2})
            self.assertIsNone(worker("publish", offer=OFFER))
            self.assertEqual(stream.browser(conn, session, owner)["phase"], "auth")
            current_generation = 2
            self.assertEqual(worker("publish", offer=OFFER), {})
            auth_login = uuid4().hex
            conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '5 minutes')", (auth_login, owner))
            self.assertEqual(stream.browser(conn, session, owner, {"generation": 2, "answer": ANSWER},
                                            login_hash=auth_login), {})
            retry = {"generation": 2, "operation": "retry"}
            self.assertIsNone(stream.browser(conn, session, owner, retry, login_hash=uuid4().hex))
            self.assertEqual(stream.browser(conn, session, owner, retry, login_hash=auth_login), {})
            self.assertTrue(worker("poll")["retry_requested"])
            self.assertIsNone(worker("ready"))
            self.assertIsNone(conn.execute("SELECT ready_at FROM sessions WHERE id=%s", (session,)).fetchone()["ready_at"])
            auth = WindowsMediaExchange(
                lambda **payload: stream.worker(conn, "rig2", GPU, str(session), payload), 2,
                lambda endpoints: nullcontext())
            self.assertEqual(auth.exchange(OFFER), ANSWER)
            game = auth.handoff("game", stop_sender=lambda: not auth.media_permitted.is_set())
            self.assertEqual(game.generation, 3)
            self.assertIsNone(worker("revoke"))
            self.assertIsNone(stream.browser(conn, session, owner)["offer"])
            current_generation = 3
            self.assertFalse(worker("poll")["retry_requested"])
            self.assertIsNone(worker("ready"))
            self.assertEqual(worker("publish", offer=OFFER), {})
            self.assertEqual(stream.browser(conn, session, owner)["offer"], OFFER)
            origin = "https://dashboard.example.test"
            path = f"/api/sessions/{session}/windows-signal"
            with patch.dict(os.environ, APP_ORIGIN=origin, PCG_WINDOWS_CUSTOMER_STREAM="1"), patch(
                "app.db", side_effect=lambda: nullcontext(conn)
            ):
                self.assertEqual(app.test_client().get(path, base_url=origin).status_code, 401)
                for username, expected in ((owner, 200), (other, 404)):
                    secret = uuid4().hex
                    conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '5 minutes')",
                                 (digest(secret), username))
                    client = app.test_client()
                    client.set_cookie("__Host-pcg-auth", secret, domain="dashboard.example.test")
                    self.assertEqual(client.get(path, base_url=origin).status_code, expected)
                    if expected == 200:
                        login_hash = digest(secret)
                        self.assertEqual(client.post(path, base_url=origin,
                                         json={"generation": 3, "answer": ANSWER}).status_code, 403)
            with self.assertRaises(ValueError):
                stream.browser(conn, session, owner, {"generation": 3,
                               "answer": ANSWER.replace("typ host", "typ relay")}, login_hash=login_hash)
            with self.assertRaises(ValueError):
                stream.browser(conn, session, owner, {"generation": 3,
                               "answer": ANSWER.replace("192.168.1.140", "192.168.1.141")}, login_hash=login_hash)
            self.assertIsNone(stream.browser(conn, session, owner, {"generation": 2, "answer": ANSWER}))
            self.assertEqual(stream.browser(conn, session, owner, {"generation": 3, "answer": ANSWER},
                                            login_hash=login_hash), {})
            self.assertEqual(worker("poll")["answer"], ANSWER)
            authorized = []

            @contextmanager
            def permit(endpoints):
                authorized.append(set(endpoints))
                try:
                    yield
                finally:
                    authorized.clear()

            exchange = WindowsMediaExchange(
                lambda **payload: stream.worker(conn, "rig2", GPU, str(session), payload), 3, permit
            )
            self.assertEqual(exchange.exchange(OFFER), ANSWER)
            self.assertEqual(authorized, [{("192.168.1.140", 50000)}])
            self.assertIsNone(worker("ready"))
            self.assertEqual(stream.browser(conn, session, owner, {"generation": 3, "operation": "frame"},
                                            login_hash=login_hash), {})
            self.assertEqual(exchange.request("ready"), {})
            ready_at = conn.execute("SELECT ready_at FROM sessions WHERE id=%s", (session,)).fetchone()["ready_at"]
            self.assertIsNotNone(ready_at)
            self.assertEqual(worker("ready"), {})
            self.assertEqual(conn.execute("SELECT ready_at FROM sessions WHERE id=%s", (session,)).fetchone()["ready_at"], ready_at)
            with conn.transaction(force_rollback=True):
                transition(conn, session, "DISCONNECTED")
                self.assertEqual(worker("select-phase", phase="game"), {"generation": 4})
                current_generation = 4
                self.assertEqual(worker("publish", offer=OFFER), {})
                self.assertIsNone(worker("ready"))
                for payload in ({"answer": ANSWER}, {"operation": "frame"}):
                    self.assertEqual(stream.browser(conn, session, owner, {"generation": 4, **payload},
                                                    login_hash=login_hash), {})
                self.assertEqual(worker("ready"), {})
                self.assertEqual(conn.execute("SELECT state,ready_at FROM sessions WHERE id=%s", (session,)).fetchone(),
                                 {"state": "READY", "ready_at": ready_at})
            current_generation = 3
            with conn.transaction(force_rollback=True):
                exchange.close()
                self.assertEqual(worker("select-phase", phase="lobby"), {"generation": 4})
                current_generation = 4
                self.assertEqual(stream.browser(conn, session, owner)["phase"], "lobby")
                self.assertIsNone(worker("publish", offer=OFFER))
                self.assertIsNone(worker("select-phase", phase="game"))
                launch = {"generation": 4, "operation": "launch"}
                self.assertIsNone(stream.browser(conn, session, owner, launch))
                self.assertEqual(stream.browser(conn, session, owner, launch, login_hash=login_hash), {})
                self.assertTrue(worker("poll")["launch_requested"])
                self.assertEqual(worker("select-phase", phase="game"), {"generation": 5})
                current_generation = 5
                self.assertFalse(worker("poll")["launch_requested"])
                self.assertEqual(worker("publish", offer=OFFER), {})
            current_generation = 3
            conn.execute("DELETE FROM login_tokens WHERE token_hash=%s", (login_hash,))
            self.assertIsNone(worker("poll"))
            exchange.monitor(sender_alive=lambda: False, media_verified=lambda: False)
            self.assertEqual(authorized, [])
            self.assertIsNone(stream.browser(conn, session, owner))
            self.assertIsNone(worker("poll"))
            conn.rollback()
