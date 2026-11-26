"""Exercise the PostgreSQL fence using an isolated schema and real concurrent writes."""
import os
from pathlib import Path
from threading import Event, Thread
from unittest import TestCase, skipUnless
from uuid import uuid4

import psycopg
from psycopg import sql


@skipUnless(os.getenv("PCG_V2_TEST_DATABASE_URL"), "requires isolated PostgreSQL")
class MaintenanceTests(TestCase):
    def test_booking_and_session_writes_serialize_with_hold(self):
        dsn = os.environ["PCG_V2_TEST_DATABASE_URL"]
        schema = "maintenance_test_" + uuid4().hex
        acquire = "SELECT acquire_gpu_maintenance('rig2','01',%s)"
        booking = """INSERT INTO gpu_bookings(id,account_id,rig,gpu,starts_at,ends_at)
            VALUES (%s,%s,'rig2',%s,now()+interval '1 hour',now()+interval '2 hours')"""
        session = """INSERT INTO sessions(id,account_id,rig,gpu,state)
            VALUES (%s,%s,'rig2',%s,'REQUESTED')"""

        def use_schema(conn):
            conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))

        def insert_concurrently():
            try:
                with psycopg.connect(dsn) as contender:
                    use_schema(contender)
                    started.set()
                    contender.execute(booking, (uuid4(), accounts[1], "01"))
            except Exception as exc:
                errors.append(exc)

        with psycopg.connect(dsn, autocommit=True) as controller:
            controller.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                use_schema(controller)
                controller.execute(Path("schema.sql").read_text())
                controller.execute(Path("migrations/gpu-maintenance.sql").read_text())
                controller.execute("""INSERT INTO browser_rigs(rig,gpu,available)
                    VALUES ('rig2','01',true),('rig2','81',true)""")
                accounts = [controller.execute("INSERT INTO accounts(username,password) VALUES (%s,'fixture') RETURNING id",
                    (str(uuid4()),)).fetchone()[0] for _ in range(2)]
                owner = uuid4()
                existing = uuid4()
                controller.execute(booking, (existing, accounts[0], "01"))
                self.assertFalse(controller.execute(acquire, (owner,)).fetchone()[0])
                controller.execute("UPDATE gpu_bookings SET released_at=now() WHERE id=%s", (existing,))
                active = uuid4()
                controller.execute(session, (active, accounts[0], "01"))
                self.assertFalse(controller.execute(acquire, (owner,)).fetchone()[0])
                controller.execute("UPDATE sessions SET state='FAILED' WHERE id=%s", (active,))

                started, errors = Event(), []
                with controller.transaction():
                    self.assertTrue(controller.execute(acquire, (owner,)).fetchone()[0])
                    thread = Thread(target=insert_concurrently)
                    thread.start()
                    self.assertTrue(started.wait(5))
                thread.join(10)
                self.assertFalse(thread.is_alive())
                self.assertEqual(len(errors), 1)
                self.assertIsInstance(errors[0], psycopg.errors.ExclusionViolation)
                self.assertEqual(errors[0].diag.constraint_name, "gpu_maintenance_exclusive")
                for gpu in ("01", None):
                    with self.assertRaises(psycopg.errors.ExclusionViolation):
                        controller.execute(session, (uuid4(), accounts[1], gpu))
                other = uuid4()
                controller.execute(booking, (other, accounts[1], "81"))
                with self.assertRaises(psycopg.errors.ExclusionViolation):
                    controller.execute("UPDATE gpu_bookings SET gpu='01' WHERE id=%s", (other,))
                controller.execute("UPDATE browser_rigs SET available=true")
                self.assertEqual(controller.execute("SELECT gpu,available FROM browser_rigs ORDER BY gpu").fetchall(),
                                 [("01", False), ("81", True)])
                release = "SELECT release_gpu_maintenance('rig2','01',%s)"
                self.assertFalse(controller.execute(release, (uuid4(),)).fetchone()[0])
                self.assertTrue(controller.execute(release, (owner,)).fetchone()[0])
                controller.execute(session, (uuid4(), accounts[1], "01"))
                controller.execute("UPDATE sessions SET state='FAILED' WHERE gpu='01'")

                def acquire_concurrently():
                    with psycopg.connect(dsn) as contender:
                        use_schema(contender)
                        started.set()
                        results.append(contender.execute(acquire, (owner,)).fetchone()[0])

                started.clear()
                results = []
                with controller.transaction():
                    controller.execute(booking, (uuid4(), accounts[0], "01"))
                    thread = Thread(target=acquire_concurrently)
                    thread.start()
                    self.assertTrue(started.wait(5))
                thread.join(10)
                self.assertFalse(thread.is_alive())
                self.assertEqual(results, [False])
            finally:
                controller.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
