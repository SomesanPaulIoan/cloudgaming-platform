import os
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from werkzeug.security import generate_password_hash

from app import app, compact_telemetry, db

ORIGIN = "http://127.0.0.1:8873"
HEADERS = {"Origin": ORIGIN}
PASSWORD = "test-only-password"


class TelemetrySanitizerTests(unittest.TestCase):
    def test_telemetry_removes_addresses_invalid_keys_and_non_finite_numbers(self):
        value = compact_telemetry({
            "connectionState": "failed",
            "localAddress": "86.125.131.3",
            "candidateId": "fe80::1234:5678",
            "bad key": "discard",
            "ratio": float("inf"),
            "nested": {"remoteType": "srflx", "address": "192.168.1.20"},
        })
        self.assertEqual(value["connectionState"], "failed")
        self.assertEqual(value["localAddress"], "[redacted]")
        self.assertEqual(value["candidateId"], "[redacted]")
        self.assertNotIn("bad key", value)
        self.assertNotIn("ratio", value)
        self.assertEqual(value["nested"], {"remoteType": "srflx", "address": "[redacted]"})


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "dedicated PostgreSQL database required")
class ApiTests(unittest.TestCase):
    def test_session_invite_is_one_time_and_sets_login_cookie(self):
        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        os.environ["APP_ORIGIN"] = ORIGIN
        email = "invite-" + uuid4().hex + "@example.test"
        token = secrets.token_urlsafe(32)
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            conn.execute(Path("migrations/session-invites.sql").read_text())
            account = conn.execute("""INSERT INTO accounts
                (username,password,email,email_verified_at,access_status)
                VALUES (%s,%s,%s,now(),'APPROVED') RETURNING id""",
                (email, generate_password_hash(PASSWORD), email)).fetchone()["id"]
            conn.execute("""INSERT INTO session_invites
                (token_hash,account_id,game_app_id,rig,gpu,duration_seconds,expires_at)
                VALUES (encode(digest(%s,'sha256'),'hex'),%s,2357570,'rig4',
                        'GPU-invite',3600,clock_timestamp()+interval '1 hour')""",
                (token, account))
        client = app.test_client()
        accepted = client.post("/api/session-invite", headers=HEADERS, json={"token": token})
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json["game_app_id"], 2357570)
        self.assertIsNotNone(client.get_cookie("gaming_auth"))
        reused = client.post("/api/session-invite", headers=HEADERS, json={"token": token})
        self.assertEqual(reused.status_code, 404)

    def test_stream_telemetry_is_owned_sanitized_and_rate_limited(self):
        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        os.environ["APP_ORIGIN"] = ORIGIN
        username = "u-" + uuid4().hex
        session = uuid4()
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            account = conn.execute("""INSERT INTO accounts
                (username,password,email,email_verified_at,access_status)
                VALUES (%s,%s,%s,now(),'APPROVED') RETURNING id""",
                (username, generate_password_hash(PASSWORD), username + "@example.test")).fetchone()["id"]
            conn.execute("""INSERT INTO sessions(id,account_id,rig,gpu,state,game_app_id)
                VALUES (%s,%s,'rig-telemetry','GPU-telemetry','PREPARING_STREAM',3240220)""",
                (session, account))
        client = app.test_client()
        self.assertEqual(client.post("/api/login", headers=HEADERS,
            json={"email": username + "@example.test", "password": PASSWORD}).status_code, 200)
        payload = {"connectionState": "checking", "offerCandidates": {"byType": {"srflx": 1}},
                   "selectedPair": {"localPort": 51234, "remotePort": 51987},
                   "localAddress": "86.125.131.3"}
        first = client.post(f"/api/sessions/{session}/stream-telemetry", headers=HEADERS, json=payload)
        second = client.post(f"/api/sessions/{session}/stream-telemetry", headers=HEADERS, json=payload)
        self.assertEqual((first.status_code, second.status_code), (204, 204))
        with db() as conn:
            rows = conn.execute("""SELECT metrics FROM session_stream_telemetry
                WHERE session_id=%s""", (session,)).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["metrics"]["localAddress"], "[redacted]")
        self.assertEqual(rows[0]["metrics"]["selectedPair"],
                         {"localPort": 51234, "remotePort": 51987})

    def test_login_credit_concurrency_permissions_and_blocked_start(self):
        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        os.environ["APP_ORIGIN"] = ORIGIN
        admin, user = "a-" + uuid4().hex, "u-" + uuid4().hex
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            conn.execute("INSERT INTO accounts(username,password,admin,email,email_verified_at,access_status) VALUES (%s,%s,true,%s,now(),'APPROVED')",
                         (admin, generate_password_hash(PASSWORD), admin + "@example.test"))
        client = app.test_client()
        self.assertEqual(client.get("/api/profile").status_code, 401)
        self.assertEqual(client.post("/api/login", json={}, headers={"Origin": "http://other"}).status_code, 403)
        self.assertEqual(client.post("/api/login", headers=HEADERS,
                                     json=dict(email=admin + "@example.test", password=PASSWORD)).status_code, 200)
        result = client.post("/api/admin/accounts", headers=HEADERS,
                             json=dict(email=user + "@example.test", password=PASSWORD, password_confirmation=PASSWORD))
        self.assertEqual(result.status_code, 201)
        user_id = result.json["id"]
        self.assertEqual(client.post("/api/login", headers=HEADERS,
                                     json=dict(username=admin, password=PASSWORD)).status_code, 400)
        pending = app.test_client()
        self.assertEqual(pending.post("/api/login", headers=HEADERS,
                                      json=dict(email=user + "@example.test", password=PASSWORD)).status_code, 403)
        with db() as conn:
            conn.execute("UPDATE accounts SET email_verified_at=now() WHERE id=%s", (user_id,))
        payload = dict(account=user_id, hours=10, request_id=str(uuid4()))
        cookie = client.get_cookie("gaming_auth").value

        def credit(_):
            other = app.test_client()
            other.set_cookie("gaming_auth", cookie)
            return other.post("/api/admin/credit", json=payload, headers=HEADERS).json

        with ThreadPoolExecutor(4) as executor:
            self.assertEqual(list(executor.map(credit, range(4))), [{"seconds": 36000}] * 4)
        account = app.test_client()
        self.assertEqual(account.post("/api/login", headers=HEADERS,
                                      json=dict(email=user + "@example.test", password=PASSWORD)).status_code, 200)
        self.assertEqual(account.get("/api/admin/overview").status_code, 403)
        self.assertEqual(account.get("/api/profile").json["seconds"], 36000)
        self.assertEqual(len(account.get("/api/wallet").json), 1)
        self.assertEqual(account.post("/api/sessions", headers=HEADERS, json={}).status_code, 503)
        self.assertEqual(account.get("/api/profile").json["seconds"], 36000)
        self.assertEqual(account.post("/api/logout", headers=HEADERS, json={}).status_code, 200)
        self.assertEqual(account.get("/api/profile").status_code, 401)

    def test_free_packages_are_idempotent_and_credit_the_signed_in_account(self):
        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        os.environ["APP_ORIGIN"] = ORIGIN
        user = "u-" + uuid4().hex
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            conn.execute("INSERT INTO accounts(username,password,email,email_verified_at,access_status) VALUES (%s,%s,%s,now(),'APPROVED')",
                         (user, generate_password_hash(PASSWORD), user + "@example.test"))
            other = conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'fixture') RETURNING id",
                                 (uuid4().hex,)).fetchone()["id"]
        client = app.test_client()
        route = "/api/wallet/purchase"
        payload = dict(account=other, hours=10, request_id=str(uuid4()))
        self.assertEqual(client.post(route, headers=HEADERS, json=payload).status_code, 401)
        self.assertEqual(client.post("/api/login", headers=HEADERS,
                                     json=dict(email=user + "@example.test", password=PASSWORD)).status_code, 200)
        self.assertEqual(client.post(route, headers={"Origin": "https://other.invalid"},
                                     json=payload).status_code, 403)
        self.assertEqual(client.post(route, headers=HEADERS, json={**payload, "hours": 9}).status_code, 400)
        cookie = client.get_cookie("gaming_auth").value

        def purchase(_):
            retry = app.test_client()
            retry.set_cookie("gaming_auth", cookie)
            return retry.post(route, headers=HEADERS, json=payload).json

        with ThreadPoolExecutor(4) as executor:
            self.assertEqual(list(executor.map(purchase, range(4))), [{"seconds": 36000}] * 4)
        self.assertEqual(client.post(route, headers=HEADERS, json={**payload, "hours": 2}).status_code, 409)
        ledger = client.get("/api/wallet").json
        self.assertEqual([(entry["delta"], entry["reason"]) for entry in ledger],
                         [(36000, "Pachet gratuit · 10 ore")])
        with db() as conn:
            self.assertIsNone(conn.execute("SELECT id FROM ledger WHERE account_id=%s", (other,)).fetchone())

    def test_password_reset_consumes_token_and_revokes_old_login(self):
        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        os.environ["APP_ORIGIN"] = ORIGIN
        email = uuid4().hex + "@example.test"
        client = app.test_client()
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            conn.execute(Path("migrations/password-reset.sql").read_text())
            conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at,access_status)
                VALUES (%s,%s,%s,now(),'APPROVED')""", (email, generate_password_hash(PASSWORD), email))
        self.assertEqual(client.get("/reseteaza-parola").headers["Cache-Control"], "no-store")
        self.assertEqual(client.post("/api/login", json={"email": email, "password": PASSWORD},
                                     headers=HEADERS).status_code, 200)
        with patch("app.mail_enabled", return_value=True), patch("app.send_password_reset") as mail:
            for address in (email, email, "unknown@example.test"):
                response = client.post("/api/password-reset/request", json={"email": address},
                                       headers=HEADERS)
                self.assertEqual((response.status_code, response.json), (202, {"ok": True}))
            mail.assert_called_once()
            token = mail.call_args.args[1]
        new_password = "new-test-only-password"
        data = {"token": token, "password": new_password, "password_confirmation": new_password}
        with ThreadPoolExecutor(2) as executor:
            statuses = list(executor.map(lambda _: app.test_client().post(
                "/api/password-reset/confirm", json=data, headers=HEADERS).status_code, range(2)))
        self.assertEqual(sorted(statuses), [200, 400])
        self.assertEqual(client.get("/api/profile").status_code, 401)
        for password, status in ((PASSWORD, 401), (new_password, 200)):
            self.assertEqual(client.post("/api/login", json={"email": email, "password": password},
                                         headers=HEADERS).status_code, status)

    def test_email_confirmation_and_contact_permissions(self):
        from account_services import TERMS_VERSION

        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        os.environ["APP_ORIGIN"] = ORIGIN
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
        email = f"{uuid4().hex}@example.test"
        user = app.test_client()
        details = {"email": email, "password": PASSWORD, "password_confirmation": PASSWORD,
                   "terms": TERMS_VERSION, "message": "Te rog să aprobi accesul la pilot."}
        login = {"email": email.upper(), "password": PASSWORD}
        with patch("app.registration_enabled", return_value=False):
            self.assertEqual(user.post("/api/register", json=details, headers=HEADERS).status_code, 403)
        with (patch("app.registration_enabled", return_value=True),
              patch("app.mail_enabled", return_value=True), patch("app.send_verification") as send):
            self.assertEqual(user.post("/api/register", json={**details, "terms": "old"},
                                       headers=HEADERS).status_code, 400)
            self.assertEqual(user.post("/api/register", json=details, headers=HEADERS).status_code, 202)
            self.assertEqual(user.post("/api/login", json=login, headers=HEADERS).status_code, 403)
            address, token = send.call_args.args
            self.assertEqual(address, email)
            self.assertEqual(user.post("/api/resend-email", json={"email": email},
                                       headers=HEADERS).status_code, 202)
            send.assert_called_once()
        admin = app.test_client()
        name = "a-" + uuid4().hex
        with db() as conn:
            conn.execute("INSERT INTO accounts(username,password,admin,email,email_verified_at,access_status) VALUES (%s,%s,true,%s,now(),'APPROVED')",
                         (name, generate_password_hash(PASSWORD), name + "@example.test"))
        self.assertEqual(admin.post("/api/login", json={"email": name + "@example.test", "password": PASSWORD}, headers=HEADERS).status_code, 200)
        self.assertTrue(admin.get("/api/profile").json["admin"])
        request = next(application for application in admin.get("/api/access-review").json if application["email"] == email)
        approval = f"/api/access-review/{request['id']}/approve"
        self.assertFalse(request["verified"])
        self.assertEqual(admin.post(approval, json={}, headers=HEADERS).status_code, 409)
        response = user.post("/api/confirm-email", json={"token": token, "password": PASSWORD}, headers=HEADERS)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["pending_approval"])
        with db() as conn:
            queued = conn.execute("""SELECT attempts,sent_at FROM access_request_notifications
                WHERE account_id=%s""", (request["id"],)).fetchone()
            self.assertEqual(queued, {"attempts": 0, "sent_at": None})
        self.assertEqual(user.post("/api/login", json=login, headers=HEADERS).status_code, 403)
        self.assertEqual(admin.post(approval, json={}, headers=HEADERS).status_code, 200)
        self.assertEqual(user.post("/api/confirm-email", json={"token": token, "password": PASSWORD}, headers=HEADERS).status_code, 400)
        self.assertEqual(user.post("/api/login", json=login, headers=HEADERS).status_code, 200)
        self.assertEqual(user.get("/api/profile").json["email"], email)
        contact = {"email": email, "message": "Mesaj de test pentru echipa pilot."}
        self.assertEqual(user.post("/api/contact", json=contact, headers=HEADERS).status_code, 201)
        self.assertEqual(user.post("/api/contact", json=contact, headers=HEADERS).status_code, 429)
        self.assertEqual(user.get("/api/admin/contact").status_code, 403)
        self.assertEqual(user.get("/api/access-review").status_code, 403)

    def test_access_request_without_smtp_and_google_requires_approval(self):
        from account_services import TERMS_VERSION
        from app import GOOGLE_STATE_COOKIE

        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        os.environ["APP_ORIGIN"] = ORIGIN
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
        user = app.test_client()
        email = uuid4().hex + "@example.test"
        details = {"email": email, "password": PASSWORD, "password_confirmation": "mismatch",
                   "terms": TERMS_VERSION, "message": "Cer acces la platformă."}
        with (patch("app.registration_enabled", return_value=True), patch("app.mail_enabled", return_value=False)):
            self.assertEqual(user.post("/api/register", json=details, headers=HEADERS).status_code, 400)
            response = user.post("/api/register", json={**details, "password_confirmation": PASSWORD}, headers=HEADERS)
            self.assertEqual(response.json["email_status"], "pending")
            self.assertEqual(user.post("/api/login", json={"email": email, "password": PASSWORD},
                                       headers=HEADERS).status_code, 403)
        with (patch("app.registration_enabled", return_value=True),
              patch("app.google_accounts.enabled", return_value=True),
              patch("app.google_accounts.authorization_url", side_effect=lambda state, *_: state),
              patch("app.google_accounts.verified_identity", return_value=(uuid4().hex, email))):
            request = user.post("/api/google/start", json={"signup": True, "message": details["message"],
                                                           "terms": TERMS_VERSION}, headers=HEADERS)
            url = "/auth/google/callback?code=test&state=" + request.json["url"]
            self.assertIn("există deja un cont", user.get(url).get_data(as_text=True))
            self.assertIsNone(user.get_cookie(GOOGLE_STATE_COOKIE))
            self.assertIn("a expirat", user.get(url).get_data(as_text=True))
        address = uuid4().hex + "@gmail.com"
        with (patch("app.registration_enabled", return_value=True),
              patch("app.google_accounts.enabled", return_value=True),
              patch("app.google_accounts.authorization_url", side_effect=lambda state, *_: state),
              patch("app.google_accounts.verified_identity", return_value=(uuid4().hex, address))):
            start = user.post("/api/google/start", json={"signup": True, "message": details["message"],
                                                          "terms": TERMS_VERSION}, headers=HEADERS)
            callback = user.get("/auth/google/callback?code=test&state=" + start.json["url"])
            self.assertIn("confirmată prin Google", callback.get_data(as_text=True))
            self.assertIsNone(user.get_cookie("gaming_auth"))

    def test_settlement_caps_balance_and_is_idempotent(self):
        from lifecycle import settle, transition

        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        session = uuid4()
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            account = conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'fixture') RETURNING id",
                                   (uuid4().hex,)).fetchone()["id"]
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,60,'CREDIT','fixture',%s)""", (account, uuid4()))
            conn.execute("""INSERT INTO sessions(id,account_id,state,ready_at)
                VALUES (%s,%s,'READY',now()-interval '5 minutes')""", (session, account))
            transition(conn, session, "STOPPING", reason="user")
            transition(conn, session, "CLEANING")
        def finish(_):
            with db() as conn:
                return settle(conn, session, "COMPLETED", cleanup_confirmed=True)
        with ThreadPoolExecutor(4) as executor:
            self.assertEqual(list(executor.map(finish, range(4))), [60] * 4)
        with db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM ledger WHERE session_id=%s",
                                          (session,)).fetchone()["n"], 1)
