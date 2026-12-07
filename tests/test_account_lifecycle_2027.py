from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from werkzeug.security import generate_password_hash
from psycopg.types.json import Jsonb

from app import app, db, digest
from account_services import TERMS_VERSION, send_approval_email, send_verification
from commerce import founder_status, release_expired_founder_reservations
from commerce_worker import settle

DSN = os.environ.get("TEST_DATABASE_URL")
ORIGIN = "https://lifecycle.example.test"
HEADERS = {"Origin": ORIGIN}
PASSWORD = "fixture-password-2027"


@unittest.skipUnless(DSN, "requires isolated PostgreSQL")
class AccountLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.environment = patch.dict(
            os.environ,
            DATABASE_URL=DSN,
            APP_ORIGIN=ORIGIN,
            SMTP_FROM="CloudGaming.ro <no-reply@example.test>",
            PCG_COMMERCE_PAYMENTS="1",
            PCG_COMMERCE_SMS="1",
        )
        cls.environment.start()
        cls.addClassCleanup(cls.environment.stop)
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            conn.execute(Path("migrations/commerce.sql").read_text())
            conn.execute(Path("migrations/commerce-delivery.sql").read_text())
            conn.execute(Path("migrations/account-lifecycle-2027.sql").read_text())
            conn.execute(Path("migrations/founder-pack-2027.sql").read_text())

    def create_admin(self):
        email = f"admin-{uuid4().hex}@example.test"
        with db() as conn:
            conn.execute("""INSERT INTO accounts(username,password,admin,email,email_verified_at,access_state)
                VALUES (%s,%s,true,%s,now(),'APPROVED')""",
                (uuid4().hex, generate_password_hash(PASSWORD), email))
        client = app.test_client()
        self.assertEqual(client.post("/api/login", json={"email": email, "password": PASSWORD},
                                     headers=HEADERS).status_code, 200)
        return client

    def reset_founder(self):
        with db() as conn:
            orders = [row["id"] for row in conn.execute(
                "SELECT id FROM commerce_orders WHERE product_code='FOUNDER'").fetchall()]
            if orders:
                conn.execute("DELETE FROM commerce_invoices WHERE order_id=ANY(%s::uuid[])", (orders,))
                conn.execute("DELETE FROM founder_pack_awards WHERE order_id=ANY(%s::uuid[])", (orders,))
                conn.execute("""UPDATE founder_pack_slots SET order_id=NULL,awarded_at=NULL,
                    reserved_until=NULL WHERE order_id=ANY(%s::uuid[])""", (orders,))
                conn.execute("DELETE FROM commerce_orders WHERE id=ANY(%s::uuid[])", (orders,))
            conn.execute("DELETE FROM founder_pack_awards")
            conn.execute("DELETE FROM founder_pack_slots")
            conn.execute("INSERT INTO founder_pack_slots(slot_no) SELECT generate_series(1,100)")
            conn.execute("""UPDATE founder_pack_settings SET enabled=true,
                updated_at=now() WHERE singleton""")

    def test_register_confirm_wait_and_approve(self):
        email = f"member-{uuid4().hex}@example.test"
        user = app.test_client()
        details = {
            "email": email,
            "phone": "+40722123456",
            "password": PASSWORD,
            "password_confirmation": PASSWORD,
            "terms": TERMS_VERSION,
        }
        with patch("app.mail_enabled", return_value=False):
            response = user.post("/api/register", json=details, headers=HEADERS)
            self.assertEqual(response.status_code, 202, response.json)
        with db() as conn:
            account = conn.execute("""SELECT id,access_state,phone_number FROM accounts
                WHERE email=%s""", (email,)).fetchone()
            self.assertEqual(account["access_state"], "EMAIL_UNVERIFIED")
            self.assertEqual(account["phone_number"], "+40722123456")
            token = "v" * 43
            conn.execute("""INSERT INTO account_email_verifications(account_id,token_hash,expires_at)
                VALUES (%s,%s,now()+interval '1 hour')""",
                (account["id"], hashlib.sha256(token.encode()).hexdigest()))
        response = user.post("/api/confirm-email", json={"token": token}, headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json["pending_approval"])
        self.assertEqual(user.get("/asteptare").status_code, 200)
        pending = app.test_client().post("/api/login", json={"email": email, "password": PASSWORD},
                                         headers=HEADERS)
        self.assertEqual(pending.status_code, 403)
        self.assertEqual(pending.json["state"], "PENDING_APPROVAL")
        self.assertEqual(pending.json["redirect"], "/asteptare")

        admin = self.create_admin()
        response = admin.post(f"/api/access-review/{account['id']}/approve", json={}, headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json["state"], "APPROVED")
        response = user.post("/api/login", json={"email": email, "password": PASSWORD}, headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.json)
        profile = user.get("/api/profile").json
        self.assertEqual(profile["phone"], "+40722123456")
        self.assertFalse(profile["founding_member"])

        duplicate = admin.post(f"/api/access-review/{account['id']}/approve", json={}, headers=HEADERS)
        self.assertEqual(duplicate.status_code, 200)
        with db() as conn:
            self.assertEqual(conn.execute("""SELECT count(*) AS n FROM account_approved_notifications
                WHERE account_id=%s""", (account["id"],)).fetchone()["n"], 1)
            self.assertEqual(conn.execute("""SELECT count(*) AS n FROM account_admin_audit
                WHERE account_id=%s""", (account["id"],)).fetchone()["n"], 2)

    def test_rejected_and_suspended_accounts_are_blocked(self):
        admin = self.create_admin()
        email = f"blocked-{uuid4().hex}@example.test"
        with db() as conn:
            account = conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at,access_state)
                VALUES (%s,%s,%s,now(),'PENDING_APPROVAL') RETURNING id""",
                (uuid4().hex, generate_password_hash(PASSWORD), email)).fetchone()["id"]
            conn.execute("INSERT INTO account_access_requests(account_id) VALUES (%s)", (account,))
        self.assertEqual(admin.post(f"/api/access-review/{account}/reject", json={"reason": "Test"},
                                     headers=HEADERS).status_code, 200)
        response = app.test_client().post("/api/login", json={"email": email, "password": PASSWORD},
                                          headers=HEADERS)
        self.assertEqual((response.status_code, response.json["state"]), (403, "REJECTED"))
        # Rejection is not a silent approval path.
        self.assertEqual(admin.post(f"/api/access-review/{account}/restore", json={},
                                     headers=HEADERS).status_code, 409)

    def test_founder_limit_is_transactional_and_payment_is_idempotent(self):
        self.reset_founder()
        clients = []
        with db() as conn:
            conn.execute("""DELETE FROM login_tokens WHERE account_id IN
                (SELECT id FROM accounts WHERE email LIKE 'founder-test-%@example.test')""")
            conn.execute("""DELETE FROM accounts WHERE email LIKE 'founder-test-%@example.test'""")
            password = generate_password_hash(PASSWORD)
            for index in range(101):
                account = conn.execute("""INSERT INTO accounts(
                    username,password,email,email_verified_at,access_state)
                    VALUES (%s,%s,%s,now(),'APPROVED') RETURNING id""",
                    (f"founder-{uuid4().hex}", password,
                     f"founder-test-{index:03d}-{uuid4().hex}@example.test")).fetchone()
                token = uuid4().hex + uuid4().hex
                conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '1 hour')",
                             (digest(token), account["id"]))
                client = app.test_client()
                client.set_cookie("__Host-pcg-auth", token)
                clients.append(client)
        billing = {"type": "person", "name": "Founder Test", "address": "Street",
                   "city": "Bistrita", "county": "Bistrita-Nasaud"}
        def create(client):
            return client.post("/api/commerce/orders", headers=HEADERS, json={
                "hours": 10, "product": "FOUNDER", "request_id": str(uuid4()), "billing": billing,
            }).status_code
        with ThreadPoolExecutor(max_workers=16) as pool:
            statuses = list(pool.map(create, clients))
        self.assertEqual(statuses.count(202), 100)
        self.assertEqual(statuses.count(409), 1)
        with db() as conn:
            order = conn.execute("""SELECT id,account_id FROM commerce_orders
                WHERE product_code='FOUNDER' AND state='PENDING' ORDER BY created_at LIMIT 1""").fetchone()
            settle(conn, order["id"], order["account_id"], "completed")
            settle(conn, order["id"], order["account_id"], "completed")
            self.assertEqual(conn.execute("""SELECT count(*) AS n,sum(delta) AS total FROM ledger
                WHERE request_id=%s""", (order["id"],)).fetchone(),
                {"n": 1, "total": 36000})
            self.assertEqual(conn.execute("""SELECT count(*) AS n FROM founder_pack_awards
                WHERE order_id=%s AND revoked_at IS NULL""", (order["id"],)).fetchone()["n"], 1)
            settle(conn, order["id"], order["account_id"], "refunded")
            self.assertEqual(conn.execute("""SELECT count(*) AS n FROM founder_pack_awards
                WHERE order_id=%s AND revoked_at IS NOT NULL""", (order["id"],)).fetchone()["n"], 1)

    def test_premium_email_templates(self):
        with patch("account_services.send_mail") as delivery:
            send_verification("client@example.test", "x" * 43)
            send_approval_email("client@example.test", beta_mode=True)
        self.assertEqual(delivery.call_count, 2)
        verification, approval = [call.args[0] for call in delivery.call_args_list]
        self.assertEqual(verification["Subject"], "Confirmă-ți adresa de email | CloudGaming.ro")
        self.assertEqual(approval["Subject"], "Ai primit acces la CloudGaming.ro! 🎮")
        self.assertTrue(any(part.get_content_type() == "text/html" for part in approval.walk()))
        self.assertTrue(any(part.get_content_type() == "text/plain" for part in approval.walk()))

    def test_expired_checkout_reservation_is_released(self):
        self.reset_founder()
        email = f"expiry-{uuid4().hex}@example.test"
        with db() as conn:
            account = conn.execute("""INSERT INTO accounts(
                username,password,email,email_verified_at,access_state)
                VALUES (%s,%s,%s,now(),'APPROVED') RETURNING id""",
                (uuid4().hex, generate_password_hash(PASSWORD), email)).fetchone()["id"]
            token = uuid4().hex + uuid4().hex
            conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '1 hour')",
                         (digest(token), account))
            slot = conn.execute("""SELECT slot_no FROM founder_pack_slots
                WHERE order_id IS NULL AND awarded_at IS NULL ORDER BY slot_no LIMIT 1""").fetchone()["slot_no"]
            order = uuid4()
            conn.execute("""INSERT INTO commerce_orders(
                id,account_id,request_id,hours,amount,billing,product_code,
                stock_reserved_until)
                VALUES (%s,%s,%s,10,2900,%s,'FOUNDER',now()-interval '1 minute')""",
                (order, account, uuid4(), Jsonb({"type": "person"})))
            conn.execute("""UPDATE founder_pack_slots SET order_id=%s,
                reserved_until=now()-interval '1 minute' WHERE slot_no=%s""", (order, slot))
        with db() as conn:
            release_expired_founder_reservations(conn)
            self.assertEqual(conn.execute("SELECT state FROM commerce_orders WHERE id=%s",
                                          (order,)).fetchone()["state"], "EXPIRED")
            self.assertIsNone(conn.execute("SELECT order_id FROM founder_pack_slots WHERE slot_no=%s",
                                           (slot,)).fetchone()["order_id"])
            self.assertGreater(founder_status(conn)["available"], 0)
        client = app.test_client()
        client.set_cookie("__Host-pcg-auth", token)
        self.assertEqual(client.post("/api/commerce/orders", headers=HEADERS, json={
            "hours": 10, "product": "FOUNDER", "request_id": str(uuid4()),
            "billing": {"type": "person", "name": "Test", "address": "Street",
                        "city": "Bistrita", "county": "Bistrita-Nasaud"},
        }).status_code, 202)
