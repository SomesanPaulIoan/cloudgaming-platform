import os
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

import windows_customer_stream as stream
from windows_media_exchange import WindowsMediaExchange
from app import app, digest
from browser_rig import claim
from lifecycle import transition

DSN = os.environ.get("TEST_DATABASE_URL")
GPU = "GPU-1ec8e934-9f53-ad06-d20c-20b151963b46"
OFFER = "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"
ANSWER = OFFER + "a=candidate:1 1 UDP 2122260223 192.168.1.140 50000 typ host\r\n"


@skipUnless(DSN, "requires isolated PostgreSQL")
class CustomerStreamTests(TestCase):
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
            def worker(operation, **kwargs):
                return stream.worker(conn, "rig2", GPU, str(session),
                                     {"operation": operation, "generation": 1, **kwargs})

            with self.assertRaises(LookupError):
                stream.browser(conn, session, other)
            with self.assertRaises(LookupError):
                stream.worker(conn, "rig3", GPU, str(session), {"operation": "poll", "generation": 1})
            self.assertIsNone(claim(conn, "rig2", GPU))
            self.assertEqual(worker("claim"), {})
            for state in ("PREPARING_GPU", "CREATING_VM", "BOOTING_VM", "PREPARING_STREAM"):
                transition(conn, session, state)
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
                                         json={"generation": 1, "answer": ANSWER}).status_code, 403)
            with self.assertRaises(ValueError):
                stream.browser(conn, session, owner, {"generation": 1,
                               "answer": ANSWER.replace("192.168.1.140", "192.168.1.141")}, login_hash=login_hash)
            self.assertIsNone(stream.browser(conn, session, owner, {"generation": 2, "answer": ANSWER}))
            self.assertEqual(stream.browser(conn, session, owner, {"generation": 1, "answer": ANSWER},
                                            login_hash=login_hash), {})
            self.assertEqual(worker("poll")["answer"], ANSWER)
            authorized = []

            @contextmanager
            def permit(ip, port):
                authorized.append((ip, port))
                try:
                    yield
                finally:
                    authorized.clear()

            exchange = WindowsMediaExchange(
                lambda **payload: stream.worker(conn, "rig2", GPU, str(session), payload), 1, permit
            )
            self.assertEqual(exchange.exchange(OFFER), ANSWER)
            self.assertEqual(authorized, [("192.168.1.140", 50000)])
            self.assertEqual(exchange.request("ready"), {})
            ready_at = conn.execute("SELECT ready_at FROM sessions WHERE id=%s", (session,)).fetchone()["ready_at"]
            self.assertIsNotNone(ready_at)
            self.assertEqual(worker("ready"), {})
            self.assertEqual(conn.execute("SELECT ready_at FROM sessions WHERE id=%s", (session,)).fetchone()["ready_at"], ready_at)
            conn.execute("DELETE FROM login_tokens WHERE token_hash=%s", (login_hash,))
            self.assertIsNone(worker("poll"))
            exchange.monitor(sender_alive=lambda: False, media_verified=lambda: False)
            self.assertEqual(authorized, [])
            self.assertIsNone(stream.browser(conn, session, owner))
            self.assertIsNone(worker("poll"))
            conn.rollback()
