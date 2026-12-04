import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from werkzeug.security import generate_password_hash

from app import app, db
from lifecycle import settle, transition
import scheduling
import waitlist
import health_monitor
from windows_customer_stream import private_slots

DSN = os.environ.get("TEST_DATABASE_URL")
ORIGIN = "https://dashboard.example.test"
PASSWORD = "test-only-long-password"


@unittest.skipUnless(DSN, "requires isolated PostgreSQL")
class AccessAndCompensationTests(unittest.TestCase):
    def setUp(self):
        os.environ["DATABASE_URL"] = DSN
        os.environ["APP_ORIGIN"] = ORIGIN
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())

    def account(self, *, admin=False, verified=True, status="PENDING"):
        email = f"{uuid4().hex}@example.test"
        with db() as conn:
            return conn.execute("""INSERT INTO accounts
                (username,password,admin,email,email_verified_at,access_status)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                (uuid4().hex, generate_password_hash(PASSWORD), admin, email,
                 "now()" if verified else None, status)).fetchone()["id"]

    def test_migration_is_fail_closed_and_bulk_approval_is_audited(self):
        admin = self.account(admin=True, status="APPROVED")
        approved_history = self.account(status="PENDING")
        unknown = self.account(status="PENDING")
        with db() as conn:
            conn.execute("DELETE FROM account_access_status_bootstrap")
            conn.execute("""INSERT INTO account_access_requests(account_id,message,approved_at,approved_by)
                VALUES (%s,'istoric',now(),%s)""", (approved_history, admin))
            conn.execute("""INSERT INTO account_access_requests(account_id,message)
                VALUES (%s,'cerere nouă')""", (unknown,))
            conn.execute(Path("migrations/account-access-status.sql").read_text())
            self.assertEqual(conn.execute("SELECT access_status FROM accounts WHERE id=%s",
                                          (approved_history,)).fetchone()["access_status"], "APPROVED")
            self.assertEqual(conn.execute("SELECT access_status FROM accounts WHERE id=%s",
                                          (unknown,)).fetchone()["access_status"], "PENDING")

        client = app.test_client()
        with db() as conn:
            admin_email = conn.execute("SELECT email FROM accounts WHERE id=%s", (admin,)).fetchone()["email"]
        self.assertEqual(client.post("/api/login", headers={"Origin": ORIGIN}, json={
            "email": admin_email, "password": PASSWORD}).status_code, 200)
        response = client.post("/api/access-review/approve", headers={"Origin": ORIGIN},
                               json={"accounts": [unknown]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["approved"], [unknown])
        with db() as conn:
            self.assertEqual(conn.execute("SELECT access_status FROM accounts WHERE id=%s",
                                          (unknown,)).fetchone()["access_status"], "APPROVED")
            self.assertIsNotNone(conn.execute(
                "SELECT 1 FROM account_approved_notifications WHERE account_id=%s",
                (unknown,)).fetchone())
            self.assertIsNotNone(conn.execute(
                "SELECT 1 FROM account_access_status_audit WHERE account_id=%s AND status='APPROVED'",
                (unknown,)).fetchone())
            conn.execute("""UPDATE account_approved_notifications SET sent_at=clock_timestamp()
                WHERE account_id<>%s""", (unknown,))
        from scripts.access_request_mailer import deliver_approval
        with patch("scripts.access_request_mailer.send_access_approved") as send:
            self.assertTrue(deliver_approval())
        self.assertTrue(send.called)

    def test_premature_failure_refunds_and_adds_sixty_minutes_once(self):
        account = self.account(status="APPROVED")
        session = uuid4()
        with db() as conn:
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,7200,'CREDIT','fixture',%s)""", (account, uuid4()))
            conn.execute("""INSERT INTO sessions
                (id,account_id,rig,gpu,state,ready_at,charge_until)
                VALUES (%s,%s,'fixture-rig','GPU-%s','READY',now()-interval '10 minutes',now())""",
                (session, account, uuid4()))
            transition(conn, session, "STOPPING", reason="Defecțiune de infrastructură")
            transition(conn, session, "CLEANING")
            billed = settle(conn, session, "FAILED", cleanup_confirmed=True)
            self.assertEqual(billed, 600)

        def snapshot():
            with db() as conn:
                return {
                    "claims": conn.execute("""SELECT refund_seconds,bonus_seconds,status
                        FROM compensation_claims WHERE account_id=%s""", (account,)).fetchall(),
                    "ledger": conn.execute("""SELECT kind,delta,funding_type FROM ledger
                        WHERE account_id=%s ORDER BY id""", (account,)).fetchall(),
                    "balance": conn.execute("""SELECT sum(delta) AS seconds FROM ledger
                        WHERE account_id=%s""", (account,)).fetchone()["seconds"],
                    "incidents": conn.execute("SELECT count(*) AS n FROM incidents").fetchone()["n"],
                    "notifications": conn.execute(
                        "SELECT count(*) AS n FROM compensation_notifications").fetchone()["n"],
                }

        first = snapshot()
        self.assertEqual(first["claims"],
                         [{"refund_seconds": 600, "bonus_seconds": 3600, "status": "POSTED"}])
        self.assertEqual(first["ledger"], [
            {"kind": "CREDIT", "delta": 7200, "funding_type": None},
            {"kind": "SESSION", "delta": -600, "funding_type": None},
            {"kind": "CORRECTION", "delta": 600, "funding_type": "REFUND"},
            {"kind": "COMPENSATION", "delta": 3600, "funding_type": "BONUS"},
        ])
        self.assertEqual(first["balance"], 10800)
        with db() as conn:
            self.assertEqual(settle(conn, session, "FAILED", cleanup_confirmed=True), billed)
        self.assertEqual(snapshot(), first)
        from scripts.access_request_mailer import deliver_compensation
        with db() as conn:
            conn.execute("""UPDATE compensation_notifications n SET sent_at=clock_timestamp()
                FROM compensation_claims c
                WHERE n.claim_id=c.id AND c.account_id<>%s""", (account,))
        with patch.dict(os.environ, SMTP_FROM="CloudGaming.ro <help@example.test>"), \
                patch("scripts.access_request_mailer.send_mail") as send:
            self.assertTrue(deliver_compensation())
        message = send.call_args.args[0]
        self.assertEqual(message["Subject"],
                         "Actualizare importantă despre sesiunea ta CloudGaming.ro")
        self.assertIn("Timp bonus oferit: 60 minute", message.get_content())

    def test_failure_before_first_frame_is_not_billed_but_grants_sixty_minutes(self):
        account = self.account(status="APPROVED")
        session = uuid4()
        with db() as conn:
            conn.execute("""INSERT INTO sessions
                (id,account_id,rig,gpu,state)
                VALUES (%s,%s,'fixture-rig','GPU-%s','REQUESTED')""",
                (session, account, uuid4()))
            transition(conn, session, "STOPPING", reason="Fluxul media nu a pornit")
            transition(conn, session, "CLEANING")
            self.assertEqual(settle(conn, session, "FAILED", cleanup_confirmed=True), 0)
            claim = conn.execute("""SELECT rule_code,cause_class,refund_seconds,bonus_seconds,status
                FROM compensation_claims WHERE session_id=%s""", (session,)).fetchone()
            self.assertEqual(claim, {
                "rule_code": "SESSION_NOT_STARTED",
                "cause_class": "PLATFORM",
                "refund_seconds": 0,
                "bonus_seconds": 3600,
                "status": "POSTED",
            })
            self.assertEqual(conn.execute("""SELECT kind,delta,funding_type
                FROM ledger WHERE account_id=%s""", (account,)).fetchall(),
                [{"kind": "COMPENSATION", "delta": 3600, "funding_type": "BONUS"}])
            self.assertEqual(settle(conn, session, "FAILED", cleanup_confirmed=True), 0)
            self.assertEqual(conn.execute("""SELECT count(*) AS count FROM compensation_claims
                WHERE session_id=%s""", (session,)).fetchone()["count"], 1)

    def test_one_fault_creates_individual_claims_for_each_user(self):
        rig, gpu = f"rig-{uuid4()}", f"GPU-{uuid4()}"
        accounts = [self.account(status="APPROVED") for _ in range(5)]
        for account in accounts:
            session = uuid4()
            with db() as conn:
                conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                    VALUES (%s,7200,'CREDIT','fixture',%s)""", (account, uuid4()))
                conn.execute("""INSERT INTO sessions
                    (id,account_id,rig,gpu,state,ready_at,charge_until)
                    VALUES (%s,%s,%s,%s,'READY',now()-interval '10 minutes',now())""",
                    (session, account, rig, gpu))
                transition(conn, session, "STOPPING", reason="GPU indisponibil")
                transition(conn, session, "CLEANING")
                settle(conn, session, "FAILED", cleanup_confirmed=True)
        with db() as conn:
            incidents = conn.execute("""SELECT id,affected_users,interrupted_sessions
                FROM incidents WHERE rig=%s AND gpu=%s""", (rig, gpu)).fetchall()
            self.assertEqual(len(incidents), 1)
            self.assertEqual(incidents[0]["affected_users"], 5)
            self.assertEqual(incidents[0]["interrupted_sessions"], 5)
            claims = conn.execute("""SELECT account_id,refund_seconds,bonus_seconds
                FROM compensation_claims WHERE incident_id=%s ORDER BY account_id""",
                (incidents[0]["id"],)).fetchall()
            self.assertEqual([row["account_id"] for row in claims], sorted(accounts))
            self.assertTrue(all(row["refund_seconds"] == 600 and row["bonus_seconds"] == 3600
                                for row in claims))

    def test_platform_failure_releases_booking_hold_and_adds_sixty_minutes(self):
        account = self.account(status="APPROVED")
        booking, session = uuid4(), uuid4()
        with db() as conn:
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,7200,'CREDIT','fixture',%s)""", (account, uuid4()))
            conn.execute("""INSERT INTO browser_rigs(rig,gpu,available)
                VALUES ('rig-booking','GPU-booking',true) ON CONFLICT DO NOTHING""")
            conn.execute("""INSERT INTO gpu_bookings
                (id,account_id,rig,gpu,starts_at,ends_at,game_app_id)
                VALUES (%s,%s,'rig-booking','GPU-booking',now()-interval '1 minute',
                        now()+interval '59 minutes',3240220)""", (booking, account))
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,-3600,'ADJUSTMENT','Rezervare GPU',%s)""", (account, booking))
            conn.execute("""INSERT INTO sessions
                (id,account_id,rig,gpu,state,booking_id)
                VALUES (%s,%s,'rig-booking','GPU-booking','REQUESTED',%s)""",
                (session, account, booking))
            transition(conn, session, "STOPPING", reason="Workerul nu a preluat solicitarea")
            transition(conn, session, "CLEANING")
            self.assertEqual(settle(conn, session, "FAILED", cleanup_confirmed=True), 0)
            session = uuid4()
            conn.execute("""INSERT INTO sessions
                (id,account_id,rig,gpu,state,booking_id)
                VALUES (%s,%s,'rig-booking','GPU-booking','REQUESTED',%s)""",
                (session, account, booking))
            transition(conn, session, "STOPPING", reason="Workerul nu a preluat solicitarea")
            transition(conn, session, "CLEANING")
            self.assertEqual(settle(conn, session, "FAILED", cleanup_confirmed=True), 0)
        with db() as conn:
            claim = conn.execute("""SELECT refund_seconds,bonus_seconds,status
                FROM compensation_claims WHERE booking_id=%s""", (booking,)).fetchone()
            self.assertEqual(claim, {"refund_seconds": 3600, "bonus_seconds": 3600,
                                     "status": "POSTED"})
            self.assertEqual(conn.execute("SELECT sum(delta) AS seconds FROM ledger WHERE account_id=%s",
                                          (account,)).fetchone()["seconds"], 10800)
            self.assertIsNotNone(conn.execute("SELECT released_at FROM gpu_bookings WHERE id=%s",
                                              (booking,)).fetchone()["released_at"])

    def test_incident_email_uses_required_owner_subject_and_metrics(self):
        from scripts.access_request_mailer import deliver_incident

        incident = uuid4()
        with db() as conn:
            conn.execute("UPDATE incident_notifications SET sent_at=clock_timestamp() WHERE sent_at IS NULL")
            conn.execute("""INSERT INTO incidents
                (id,severity,status,category,incident_key,title,summary,rig,gpu,
                 affected_users,interrupted_sessions,capacity_lost,capacity_remaining,
                 refund_seconds,bonus_seconds,recovery_attempts,recovery_result)
                VALUES (%s,'CRITICAL','OPEN','TEST',%s,'GPU indisponibil pe Rig 02',
                        'Placa nu răspunde.', 'rig2','GPU-test',5,5,1,18,1500,18000,2,'Nereușită')""",
                (incident, f"test:{incident}"))
            conn.execute("INSERT INTO incident_notifications(incident_id,event) VALUES (%s,'OPENED')",
                         (incident,))
        with patch.dict(os.environ, SMTP_FROM="CloudGaming.ro <alerts@example.test>"), \
                patch("scripts.access_request_mailer.send_mail") as send:
            self.assertTrue(deliver_incident("admin@example.test"))
        message = send.call_args.args[0]
        self.assertEqual(message["Subject"],
                         "Eroare critica la cloudgaming.ro GPU indisponibil pe Rig 02")
        body = message.get_content()
        self.assertIn("Utilizatori afectați: 5", body)
        self.assertIn("Bonusuri acordate: 300 minute", body)
        with db() as conn:
            self.assertIsNotNone(conn.execute(
                "SELECT sent_at FROM incident_notifications WHERE incident_id=%s",
                (incident,)).fetchone()["sent_at"])

    def test_admin_can_resolve_incident_and_recovery_is_queued(self):
        admin = self.account(admin=True, status="APPROVED")
        incident = uuid4()
        with db() as conn:
            conn.execute("""INSERT INTO incidents
                (id,severity,status,category,incident_key,title,summary)
                VALUES (%s,'ERROR','OPEN','TEST',%s,'Test incident','Test')""",
                (incident, f"resolve:{incident}"))
            email = conn.execute("SELECT email FROM accounts WHERE id=%s", (admin,)).fetchone()["email"]
        client = app.test_client()
        self.assertEqual(client.post("/api/login", headers={"Origin": ORIGIN},
                                     json={"email": email, "password": PASSWORD}).status_code, 200)
        self.assertEqual(client.post(f"/api/admin/incidents/{incident}/resolve",
                                     headers={"Origin": ORIGIN},
                                     json={"resolution": "Componenta a revenit în parametri."}).status_code,
                         200)
        with db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM incidents WHERE id=%s",
                                          (incident,)).fetchone()["status"], "RESOLVED")
            self.assertIsNotNone(conn.execute(
                "SELECT 1 FROM incident_notifications WHERE incident_id=%s AND event='RESOLVED'",
                (incident,)).fetchone())

    def test_commercial_capacity_has_no_rig_count_allowlist(self):
        self.assertTrue(all(scheduling.commercial_rig_allowed(rig)
                            for rig in ("rig1", "rig2", "rig3", "rig4", "rig19")))
        self.assertEqual(scheduling.commercial_rig_sql("i"), "TRUE")

    def test_startup_metrics_expose_transition_durations(self):
        admin = self.account(admin=True, status="APPROVED")
        session = uuid4()
        with db() as conn:
            conn.execute("""INSERT INTO sessions
                (id,account_id,state,requested_at,ready_at)
                VALUES (%s,%s,'READY',now()-interval '100 seconds',now()-interval '40 seconds')""",
                (session, admin))
            conn.execute("INSERT INTO events(session_id,state,at) VALUES (%s,'REQUESTED',now()-interval '100 seconds')",
                         (session,))
            conn.execute("INSERT INTO events(session_id,state,at) VALUES (%s,'ALLOCATING',now()-interval '90 seconds')",
                         (session,))
            conn.execute("INSERT INTO events(session_id,state,at) VALUES (%s,'PREPARING_STREAM',now()-interval '50 seconds')",
                         (session,))
            conn.execute("INSERT INTO events(session_id,state,at) VALUES (%s,'READY',now()-interval '40 seconds')",
                         (session,))
            durations = conn.execute("""SELECT state,duration_seconds
                FROM session_transition_timings
                WHERE session_id=%s AND state<>'REQUESTED' ORDER BY at""",
                (session,)).fetchall()
            self.assertEqual([row["state"] for row in durations],
                             ["ALLOCATING", "PREPARING_STREAM", "READY"])
            self.assertEqual(durations[0]["duration_seconds"], 10)
            self.assertEqual(durations[1]["duration_seconds"], 40)
            self.assertEqual(durations[2]["duration_seconds"], 10)
        with db() as conn:
            email = conn.execute("SELECT email FROM accounts WHERE id=%s", (admin,)).fetchone()["email"]
        client = app.test_client()
        self.assertEqual(client.post("/api/login", headers={"Origin": ORIGIN},
                                     json={"email": email, "password": PASSWORD}).status_code, 200)
        response = client.get("/api/admin/startup-metrics")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["window_days"], 30)

    def test_waitlist_offers_each_healthy_slot_once_and_expires_invitations(self):
        first, second = self.account(status="APPROVED"), self.account(status="APPROVED")
        rig, gpu = f"rig-{uuid4()}", f"GPU-{uuid4()}"
        with db() as conn:
            conn.execute("UPDATE waitlist_entries SET status='CANCELLED' WHERE status IN ('WAITING','OFFERED')")
            conn.execute("UPDATE windows_catalog_slots SET last_seen=clock_timestamp()-interval '1 hour'")
            conn.execute("""INSERT INTO browser_rigs(rig,gpu,available)
                VALUES (%s,%s,true)""", (rig, gpu))
            conn.execute("""INSERT INTO windows_catalog_slots(rig,gpu,state,apps)
                VALUES (%s,%s,'idle',ARRAY[3240220])""", (rig, gpu))
            waitlist.enqueue(conn, first, 3240220)
            offered = waitlist.offer_next(conn)
            self.assertEqual((offered["account_id"], offered["rig"], offered["gpu"]),
                             (first, rig, gpu))
            with patch.dict(os.environ, PCG_WINDOWS_CUSTOMER_STREAM="1",
                            PCG_WINDOWS_CUSTOMER_ACCOUNTS="1,157"):
                self.assertIn((rig, gpu), private_slots(conn, first, 3240220))
                self.assertNotIn((rig, gpu), private_slots(conn, second, 3240220))
            waitlist.enqueue(conn, second, 3240220)
            self.assertIsNone(waitlist.offer_next(conn))
            conn.execute("""UPDATE waitlist_entries SET offer_expires_at=clock_timestamp()-interval '1 second'
                WHERE account_id=%s""", (first,))
            next_offer = waitlist.offer_next(conn)
            self.assertEqual(next_offer["account_id"], second)
            state = waitlist.status(conn, second)
            self.assertEqual(state["status"], "OFFERED")
            self.assertEqual(state["estimated_wait_seconds"], 0)
            conn.execute("""UPDATE waitlist_notifications SET sent_at=clock_timestamp()
                WHERE entry_id<>%s""", (next_offer["id"],))
        from scripts.access_request_mailer import deliver_waitlist
        with patch.dict(os.environ, SMTP_FROM="CloudGaming.ro <help@example.test>",
                        APP_ORIGIN="https://cloudgaming.ro"), \
                patch("scripts.access_request_mailer.send_mail") as send:
            self.assertTrue(deliver_waitlist())
        self.assertIn("disponibil", send.call_args.args[0]["Subject"])

    def test_rig_offline_incident_opens_once_and_resolves(self):
        rig = f"rig{uuid4().int % 900000 + 100000}"
        with db() as conn:
            conn.execute("UPDATE browser_rigs SET heartbeat=clock_timestamp()")
            health_monitor.sweep(conn)
            for index in range(2):
                gpu = f"GPU-{uuid4()}"
                conn.execute("""INSERT INTO browser_rigs(rig,gpu,available,heartbeat)
                    VALUES (%s,%s,true,clock_timestamp()-interval '2 minutes')""",
                    (rig, gpu))
                conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model)
                    VALUES (%s,%s,%s,'RTX 4090')""",
                    (rig, gpu, f"0000:{index + 1:02x}:00.0"))
            self.assertEqual(health_monitor.sweep(conn), 1)
            self.assertEqual(health_monitor.sweep(conn), 0)
            incident = conn.execute("""SELECT id,status,capacity_lost,title
                FROM incidents WHERE category='RIG_OFFLINE' AND rig=%s""", (rig,)).fetchone()
            self.assertEqual((incident["status"], incident["capacity_lost"]), ("OPEN", 2))
            self.assertTrue(incident["title"].endswith("offline"))
            self.assertIsNotNone(conn.execute(
                "SELECT 1 FROM incident_notifications WHERE incident_id=%s AND event='OPENED'",
                (incident["id"],)).fetchone())
            self.assertEqual(conn.execute("""SELECT count(*) AS n FROM asset_health
                WHERE rig=%s AND state='OFFLINE'""", (rig,)).fetchone()["n"], 4)
            conn.execute("UPDATE browser_rigs SET heartbeat=clock_timestamp() WHERE rig=%s", (rig,))
            self.assertEqual(health_monitor.sweep(conn), 1)
            self.assertEqual(conn.execute("SELECT status FROM incidents WHERE id=%s",
                                          (incident["id"],)).fetchone()["status"], "RESOLVED")
            self.assertIsNotNone(conn.execute(
                "SELECT 1 FROM incident_notifications WHERE incident_id=%s AND event='RESOLVED'",
                (incident["id"],)).fetchone())
            self.assertEqual(conn.execute("""SELECT count(*) AS n FROM asset_health
                WHERE rig=%s AND state='AVAILABLE'""", (rig,)).fetchone()["n"], 4)

    def test_power_recovery_requires_all_five_windows_slots_then_resolves(self):
        rig = f"rig{uuid4().int % 900000 + 100000}"
        with db() as conn:
            conn.execute("UPDATE browser_rigs SET heartbeat=clock_timestamp()")
            conn.execute("UPDATE windows_catalog_slots SET last_seen=clock_timestamp()")
            health_monitor.sweep(conn)
            baseline = health_monitor._remaining_capacity(conn)
            for index in range(5):
                gpu = f"GPU-{uuid4()}"
                conn.execute("""INSERT INTO browser_rigs
                    (rig,gpu,available,heartbeat,windows_catalog)
                    VALUES (%s,%s,false,clock_timestamp()-interval '2 minutes',true)""",
                    (rig, gpu))
                conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model)
                    VALUES (%s,%s,%s,'RTX 5080')""",
                    (rig, gpu, f"0000:{index + 1:02x}:00.0"))
                conn.execute("""INSERT INTO windows_catalog_slots(rig,gpu,state,apps,last_seen)
                    VALUES (%s,%s,'idle',ARRAY[3240220],clock_timestamp()-interval '2 minutes')""",
                    (rig, gpu))
            self.assertEqual(health_monitor.sweep(conn), 1)
            incident = conn.execute("""SELECT id,status,capacity_lost,capacity_remaining
                FROM incidents WHERE category='RIG_OFFLINE' AND rig=%s""", (rig,)).fetchone()
            self.assertEqual((incident["status"], incident["capacity_lost"],
                              incident["capacity_remaining"]), ("OPEN", 5, baseline))

            conn.execute("""UPDATE browser_rigs SET heartbeat=clock_timestamp()
                WHERE rig=%s AND gpu<>(
                    SELECT gpu FROM browser_rigs WHERE rig=%s ORDER BY gpu DESC LIMIT 1)""",
                (rig, rig))
            self.assertEqual(health_monitor.sweep(conn), 0)
            self.assertEqual(conn.execute("SELECT status FROM incidents WHERE id=%s",
                                          (incident["id"],)).fetchone()["status"], "OPEN")

            conn.execute("UPDATE browser_rigs SET heartbeat=clock_timestamp() WHERE rig=%s", (rig,))
            conn.execute("UPDATE windows_catalog_slots SET last_seen=clock_timestamp() WHERE rig=%s", (rig,))
            self.assertEqual(health_monitor.sweep(conn), 1)
            recovered = conn.execute("""SELECT status,capacity_remaining
                FROM incidents WHERE id=%s""", (incident["id"],)).fetchone()
            self.assertEqual(recovered["status"], "RESOLVED")
            self.assertEqual(recovered["capacity_remaining"], baseline + 5)
            self.assertIsNotNone(conn.execute("""SELECT 1 FROM incident_notifications
                WHERE incident_id=%s AND event='RESOLVED' AND sent_at IS NULL""",
                (incident["id"],)).fetchone())


if __name__ == "__main__":
    unittest.main()
