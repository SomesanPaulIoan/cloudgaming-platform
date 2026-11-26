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
                    signal.answer(conn, owner, session, 1, OFFER, authorize_media=lambda _: False)
                signal.answer(conn, owner, session, 1, OFFER, authorize_media=lambda _: True)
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
