"""QA sessions use real admission and their own opt-in allowance."""
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from werkzeug.security import generate_password_hash

from app import app, db
from browser_rig import advance, announce, claim, finish
from browser_sessions import ready
from lifecycle import transition
from staging_topology import RIG_SLOTS


@unittest.skipUnless(os.environ.get("TEST_MULTI_VM_FLEET") and os.environ.get("TEST_DATABASE_URL"),
                     "requires isolated PostgreSQL with fleet and QA migrations")
class QAEntitlementTests(unittest.TestCase):
    def test_qa_is_audited_revocable_and_never_billed(self):
        origin = "https://qa.example.test"
        headers = {"Origin": origin}
        rig = "rig4"
        bdf, slot = next(iter(RIG_SLOTS[rig].items()))
        gpu = slot.uuid
        with patch.dict(os.environ, DATABASE_URL=os.environ["TEST_DATABASE_URL"],
                        APP_ORIGIN=origin, STREAM_ORIGIN=origin, PCG_SCHEDULING_V2="1",
                        PCG_MULTI_VM_RIGS=rig):
            accounts, clients = [], []
            for _ in range(2):
                name = uuid4().hex + "@example.test"
                password = uuid4().hex
                with db() as conn:
                    account = conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at,access_status)
                        VALUES (%s,%s,%s,now(),'APPROVED') RETURNING id""",
                        (name, generate_password_hash(password), name)).fetchone()["id"]
                client = app.test_client()
                self.assertEqual(client.post("/api/login", json={"email": name, "password": password},
                                             headers=headers).status_code, 200)
                accounts.append(account)
                clients.append(client)
            with db() as conn:
                conn.execute("SELECT set_multi_vm_admission(ARRAY['rig4'])")
                announce(conn, rig, gpu, available=True)
                conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model)
                    VALUES (%s,%s,%s,'QA GPU') ON CONFLICT DO NOTHING""", (rig, gpu, bdf))
                conn.execute("""INSERT INTO game_library_builds
                    (rig,app_id,build,physical_bytes,sha256,state)
                    VALUES (%s,271590,'24129523',1,%s,'INSTALLED') ON CONFLICT DO NOTHING""", (rig, "a" * 64))
                conn.execute("""INSERT INTO qa_session_entitlements(account_id,expires_at,remaining_starts)
                    VALUES (%s,now()+interval '2 hours',1)""", (accounts[0],))
            request = {"qa": True, "rig": rig, "gpu": gpu, "game_app_id": 271590,
                       "duration_seconds": 1800, "request_id": str(uuid4())}
            self.assertEqual(clients[1].post("/api/sessions", json=request, headers=headers).status_code, 403)
            response = clients[0].post("/api/sessions", json=request, headers=headers)
            self.assertEqual(response.status_code, 202, response.json)
            session = response.json["id"]
            self.assertEqual(clients[0].post("/api/sessions", json=request, headers=headers).json["id"], session)
            self.assertEqual(clients[0].post("/api/wallet/purchase",
                json={"hours": 2, "request_id": str(uuid4())}, headers=headers).status_code, 403)
            with db() as conn:
                self.assertEqual(claim(conn, rig, gpu)["state"], "ALLOCATING")
                for state in ("PREPARING_GPU", "CREATING_VM", "BOOTING_VM", "PREPARING_STREAM"):
                    advance(conn, rig, gpu, session, state)
                advance(conn, rig, gpu, session, "READY", stream_ready=True, transport="websocket")
                self.assertIsNotNone(ready(conn, session, accounts[0]))
                self.assertIsNone(ready(conn, session, accounts[1]))
            extension = {"request_id": str(uuid4()), "duration_seconds": 1800}
            route = f"/api/sessions/{session}/extend"
            first = clients[0].post(route, json=extension, headers=headers)
            self.assertEqual(first.status_code, 200, first.json)
            self.assertEqual(clients[0].post(route, json=extension, headers=headers).json, first.json)
            self.assertEqual(clients[0].post(
                route, json={**extension, "request_id": str(uuid4())}, headers=headers).status_code, 409)
            with db() as conn:
                conn.execute("UPDATE qa_session_entitlements SET disabled_at=now() WHERE account_id=%s",
                             (accounts[0],))
                self.assertIsNone(ready(conn, session, accounts[0]))
            request["request_id"] = str(uuid4())
            self.assertEqual(clients[0].post("/api/sessions", json=request, headers=headers).status_code, 403)
            self.assertEqual(clients[0].post("/api/logout", json={}, headers=headers).status_code, 200)
            with db() as conn:
                self.assertEqual(conn.execute("SELECT state FROM sessions WHERE id=%s",
                                              (session,)).fetchone()["state"], "STOPPING")
                transition(conn, session, "CLEANING")
                self.assertEqual(finish(conn, rig, gpu, session, "COMPLETED", cleanup_confirmed=True), 0)
                self.assertEqual(conn.execute("SELECT count(*) AS n FROM ledger WHERE account_id=ANY(%s)",
                                              (accounts,)).fetchone()["n"], 0)
                self.assertIsNotNone(conn.execute("""SELECT 1 FROM events WHERE session_id=%s
                    AND detail='QA entitlement used'""", (session,)).fetchone())
