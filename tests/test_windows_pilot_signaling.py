import os
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import windows_pilot_signaling as signal


OFFER = "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"
CANDIDATE = "a=candidate:1 1 UDP 2122260223 8.8.8.8 50101 typ srflx\r\n"
TEST_DSN = os.environ.get("PCG_PILOT_SIGNAL_TEST_DSN")


class PilotSignalingTests(TestCase):
    def test_candidate_scope(self):
        self.assertEqual(signal.media_ports(OFFER + CANDIDATE, "8.8.8.8"), {50101})
        with self.assertRaises(ValueError):
            signal.media_ports(OFFER + CANDIDATE.replace("8.8.8.8", "192.168.1.5"), "8.8.8.8")
        with self.assertRaises(ValueError):
            signal.media_ports(OFFER + CANDIDATE.replace("UDP", "TCP"), "8.8.8.8")
        with self.assertRaises(ValueError):
            signal.media_ports(OFFER + CANDIDATE, "8.8.8.8", relay=True)
        candidate = CANDIDATE.replace("50101 typ srflx", "49200 typ relay")
        self.assertEqual(signal.media_ports(OFFER + candidate, "8.8.8.8", relay=True), {49200})
        with self.assertRaises(ValueError):
            signal.media_ports(OFFER + candidate.replace("49200", "49220"), "8.8.8.8", relay=True)

    def test_alternate_direct_media_keeps_one_pinned_endpoint(self):
        direct = CANDIDATE.replace("8.8.8.8", "1.1.1.1")
        relay = CANDIDATE.replace("50101 typ srflx", "49207 typ relay")
        options = {"relay": True, "direct_peer": "1.1.1.1"}
        self.assertEqual(signal.media_endpoint(OFFER + direct, "8.8.8.8", **options), ("1.1.1.1", 50101))
        self.assertEqual(signal.media_endpoint(OFFER + relay, "8.8.8.8", **options), ("8.8.8.8", 49207))
        with self.assertRaises(ValueError):
            signal.media_endpoint(OFFER + direct + relay, "8.8.8.8", **options)

    def test_lan_media_requires_one_pinned_private_host_candidate(self):
        peer = "192.168.1.5"
        local = CANDIDATE.replace("8.8.8.8", peer).replace("typ srflx", "typ host")
        self.assertEqual(signal.media_endpoint(OFFER + local, peer, lan=True), (peer, 50101))
        for candidate in (local.replace(peer, "192.168.1.6"), local.replace("typ host", "typ srflx"),
                          local + local.replace("50101", "50102")):
            with self.assertRaises(ValueError):
                signal.media_endpoint(OFFER + candidate, peer, lan=True)
        with self.assertRaises(ValueError):
            signal.media_endpoint(OFFER + local, peer)

    @skipUnless(TEST_DSN, "isolated PostgreSQL required")
    def test_owner_reconnect_fencing_and_revocation(self):
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(TEST_DSN, row_factory=dict_row) as conn:
            conn.execute(Path("migrations/windows-pilot-signaling.sql").read_text())
            with conn.transaction(force_rollback=True):
                users = [conn.execute(
                    "INSERT INTO accounts(username,password) VALUES (%s,'!') RETURNING id",
                    (uuid4().hex,)).fetchone()["id"] for _ in range(2)]
                owner, stranger = users
                job = signal.start(conn, owner)
                session = job["session_id"]
                self.assertEqual(signal.start(conn, owner), job)
                with self.assertRaises(signal.SignalingConflict):
                    signal.start(conn, stranger)
                self.assertIsNone(signal.active(conn, stranger, session))
                signal.offer(conn, owner, session, 1, OFFER)
                with self.assertRaises(ValueError):
                    signal.answer(conn, owner, session, 1, OFFER, authorize_media=lambda sdp, profile: False)
                signal.answer(conn, owner, session, 1, OFFER, authorize_media=lambda sdp, profile: True)
                self.assertEqual(signal.restart(conn, owner, session, 1), 2)
                with self.assertRaises(signal.SignalingConflict):
                    signal.offer(conn, owner, session, 1, OFFER)
                signal.offer(conn, owner, session, 2, OFFER)
                self.assertFalse(signal.revoke(conn, stranger, session))
                self.assertTrue(signal.revoke(conn, owner, session))
                self.assertIsNone(signal.active(conn, owner, session))
                with self.assertRaises(signal.SignalingConflict):
                    signal.start(conn, owner)
                self.assertFalse(signal.confirm_release(conn, uuid4()))
                self.assertTrue(signal.confirm_release(conn, session))
                self.assertNotEqual(signal.start(conn, owner)["session_id"], session)

    @skipUnless(TEST_DSN, "isolated PostgreSQL required")
    def test_profile_is_fenced_by_generation_and_video_only_rejects_audio_offer(self):
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(TEST_DSN, row_factory=dict_row) as conn:
            conn.execute(Path("migrations/windows-pilot-signaling.sql").read_text())
            with conn.transaction(force_rollback=True):
                owner = conn.execute(
                    "INSERT INTO accounts(username,password) VALUES (%s,'!') RETURNING id",
                    (uuid4().hex,)).fetchone()["id"]
                session = signal.start(conn, owner, "video-only")["session_id"]
                self.assertEqual(signal.active(conn, owner, session)["media_profile"], "video-only")
                audio = OFFER + "m=audio 9 UDP/TLS/RTP/SAVPF 97\r\n"
                with self.assertRaises(ValueError):
                    signal.offer(conn, owner, session, 1, audio)
                signal.offer(conn, owner, session, 1, OFFER)
                self.assertEqual(signal.restart(conn, owner, session, 1, "audio-10ms"), 2)
                with self.assertRaises(signal.SignalingConflict):
                    signal.offer(conn, owner, session, 1, OFFER)
                self.assertEqual(signal.active(conn, owner, session)["media_profile"], "audio-10ms")
                signal.offer(conn, owner, session, 2, audio)
                self.assertEqual(signal.restart(conn, owner, session, 2, signal.GOLDEN_PROFILE), 3)
                with self.assertRaises(ValueError):
                    signal.offer(conn, owner, session, 3, audio)
                signal.offer(conn, owner, session, 3, OFFER)
                signal.answer(conn, owner, session, 3, OFFER + CANDIDATE,
                              authorize_media=lambda sdp, profile: profile == signal.GOLDEN_PROFILE)


    @skipUnless(TEST_DSN, "isolated PostgreSQL required")
    def test_gateway_rejects_other_admin_and_cross_origin(self):
        from app import app, db, digest, login_cookie

        origin = "https://qa.example.test"
        username, token = uuid4().hex, uuid4().hex
        settings = {"DATABASE_URL": TEST_DSN, "APP_ORIGIN": origin, "PCG_V2_QA": "1",
                    "PCG_V2_WINDOWS_PILOT_OWNER": "different-admin"}
        with patch.dict(os.environ, settings):
            with db() as conn:
                admin = conn.execute(
                    "INSERT INTO accounts(username,password,admin) VALUES (%s,'!',true) RETURNING id",
                    (username,)).fetchone()["id"]
                conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '1 hour')",
                             (digest(token), admin))
            try:
                client = app.test_client()
                client.set_cookie(login_cookie(), token, domain="qa.example.test", secure=True)
                denied = client.post("/qa/windows-signal", base_url=origin,
                                     headers={"Origin": origin}, json={"action": "start"})
                self.assertEqual(denied.status_code, 404)
                foreign = client.post("/qa/windows-signal", base_url=origin,
                                      headers={"Origin": "https://other.example.test"}, json={"action": "start"})
                self.assertEqual(foreign.status_code, 403)
            finally:
                with db() as conn:
                    conn.execute("DELETE FROM login_tokens WHERE account_id=%s", (admin,))
                    conn.execute("DELETE FROM accounts WHERE id=%s", (admin,))

    @skipUnless(TEST_DSN, "isolated PostgreSQL required")
    def test_whip_offer_reaches_browser_store_and_releases_media(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import contextmanager
        from importlib.util import module_from_spec, spec_from_file_location
        from threading import Thread
        from time import monotonic, sleep
        from urllib.request import Request, urlopen
        import psycopg
        from psycopg.rows import dict_row
        from windows_pilot_controller import PilotController, PilotGeneration

        def db():
            return psycopg.connect(TEST_DSN, row_factory=dict_row)

        spec = spec_from_file_location("pilot_broker", "scripts/windows-webrtc-probe.py")
        broker = module_from_spec(spec)
        spec.loader.exec_module(broker)
        with db() as conn:
            conn.execute(Path("migrations/windows-pilot-signaling.sql").read_text())
            owner = conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'!') RETURNING id",
                                 (uuid4().hex,)).fetchone()["id"]
            job = signal.start(conn, owner)
        session = job["session_id"]
        events = []

        @contextmanager
        def permit(ip, port):
            events.append((ip, port))
            try:
                yield
            finally:
                events.append("revoked")

        controller = PilotController(db, PilotGeneration(owner, session, 1, "8.8.8.8"), permit)
        try:
            with broker.Probe(0, "sender-only", pilot=controller) as server, ThreadPoolExecutor() as pool:
                worker = Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    def sender():
                        url = f"http://127.0.0.1:{server.server_port}{server.prefix}whip"
                        request = Request(url, data=OFFER.encode(), headers={"Content-Type": "application/sdp"})
                        with urlopen(request, timeout=4) as response:
                            return response.status, response.read().decode()
                    incoming = pool.submit(sender)
                    limit = monotonic() + 2
                    while monotonic() < limit:
                        with db() as conn:
                            if signal.active(conn, owner, session)["offer"]:
                                break
                        sleep(.03)
                    with db() as conn:
                        signal.answer(conn, owner, session, 1, OFFER + CANDIDATE,
                                      authorize_media=lambda sdp, profile: signal.media_ports(sdp, "8.8.8.8") == {50101})
                    self.assertEqual(incoming.result(timeout=4), (201, OFFER + CANDIDATE))
                    self.assertEqual(events, [("8.8.8.8", 50101)])
                    with db() as conn:
                        self.assertTrue(signal.revoke(conn, owner, session))
                    controller.monitor()
                    self.assertEqual(events[-1], "revoked")
                finally:
                    controller.close()
                    server.shutdown()
                    worker.join()
        finally:
            with db() as conn:
                conn.execute("DELETE FROM v2_windows_pilot_signal WHERE session_id=%s", (session,))
                conn.execute("DELETE FROM accounts WHERE id=%s", (owner,))
