"""PostgreSQL tests for fleet admission. Physical launch is tested independently."""
from dataclasses import replace
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from app import gpu_inventory
from browser_sessions import catalog_capacity, reserve
from inventory import sample
from scheduling import eligible, pearl_restart_allowed
from scripts.browser_worker_db import perform_on_device
from staging_topology import RIG_SLOTS, session_subnet


class FleetIdentityTests(unittest.TestCase):
    def test_inventory_keeps_quarantine_visible_when_telemetry_times_out(self):
        with TemporaryDirectory() as directory:
            sysfs = Path(directory)
            quarantined = sysfs / "0000:82:00.0"
            quarantined.mkdir()
            (quarantined / "vendor").write_text("0x10de\n")
            (quarantined / "class").write_text("0x030000\n")
            slot = RIG_SLOTS["rig2"][quarantined.name]
            with patch.dict(RIG_SLOTS["rig2"], {quarantined.name: replace(slot, quarantine_reason="fixture")}), \
                    patch("inventory.os.uname") as uname, patch("inventory.subprocess.run") as run:
                uname.return_value.nodename = "paul-ioan-somesan-rig-ai-2"
                run.side_effect = subprocess.TimeoutExpired("nvidia-smi", 5)
                result = sample(sysfs, sysfs=sysfs)
            self.assertTrue(result["online"])
            self.assertFalse(result["telemetry_complete"])
            self.assertEqual(result["unobserved_gpus"], [{
                "bdf": quarantined.name, "driver": None, "state": "QUARANTINED", "eligible": False,
            }])

    def test_launch_scope_does_not_claim_quarantined_rig(self):
        from unittest.mock import Mock
        from browser_sessions import candidate_sql
        from scheduling import commercial_rig_allowed

        with patch("scheduling.launch_scope_enabled", return_value=True):
            conn = Mock()
            self.assertFalse(commercial_rig_allowed("rig4"))
            self.assertIn("r.rig IN ('rig1','rig2','rig3')", candidate_sql())
            self.assertIsNone(perform_on_device(conn, "rig4", "unused", "claim", ["multi-vm"]))
            conn.execute.assert_not_called()

    def test_all_nineteen_slots_have_unique_per_rig_egress_subnets(self):
        self.assertEqual(sum(map(len, RIG_SLOTS.values())), 19)
        for rig, slots in RIG_SLOTS.items():
            numbers = {session_subnet(rig, bdf[5:7]) for bdf in slots}
            self.assertEqual(len(numbers), len(slots))
            self.assertNotIn(248, numbers)  # Existing legacy uplink.


@unittest.skipUnless(os.environ.get("TEST_MULTI_VM_FLEET") and os.environ.get("TEST_DATABASE_URL"),
                     "requires isolated PostgreSQL with the fleet migration")
class FleetAdmissionTests(unittest.TestCase):
    def test_booking_cuts_off_only_its_gpu_on_multi_vm_rigs(self):
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], row_factory=dict_row) as conn:
            with conn.transaction(force_rollback=True):
                conn.execute("UPDATE sessions SET state='COMPLETED' WHERE rig='rig4'")
                conn.execute("SELECT set_multi_vm_admission(ARRAY['rig4'])")
                gpu, other = (slot.uuid for slot in list(RIG_SLOTS["rig4"].values())[:2])
                with patch.dict(os.environ, PCG_MULTI_VM_RIGS="rig4"):
                    for device in (gpu, other):
                        perform_on_device(conn, "rig4", device, "advertise", ["on", "multi-vm"])
                owner, guest = [conn.execute(
                    "INSERT INTO accounts(username,password) VALUES (%s,'fixture') RETURNING id",
                    (str(uuid4()),),
                ).fetchone()["id"] for _ in range(2)]
                booking = """INSERT INTO gpu_bookings(id,account_id,rig,gpu,starts_at,ends_at)
                             VALUES (%s,%s,'rig4',%s,now()+interval '1 hour',now()+interval '2 hours')"""
                conn.execute(booking, (uuid4(), owner, gpu))
                with self.assertRaises(psycopg.errors.ExclusionViolation):
                    with conn.transaction():
                        conn.execute(booking, (uuid4(), guest, gpu))

                sessions = {device: uuid4() for device in (gpu, other)}
                for device, session in sessions.items():
                    conn.execute("""INSERT INTO sessions(id,account_id,rig,gpu,state)
                        VALUES (%s,%s,'rig4',%s,'COMPLETED')""", (session, guest, device))

                def deadline(device):
                    return conn.execute("SELECT reservation_until FROM session_access_deadline WHERE id=%s",
                                        (sessions[device],)).fetchone()["reservation_until"]

                self.assertIsNotNone(deadline(gpu))
                self.assertIsNone(deadline(other))
                conn.execute("SELECT set_multi_vm_admission(ARRAY[]::text[])")
                self.assertEqual(deadline(gpu), deadline(other))

    def test_pearl_is_deferred_only_for_a_near_unreleased_booking_on_that_gpu(self):
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], row_factory=dict_row) as conn:
            with conn.transaction(force_rollback=True):
                conn.execute("UPDATE sessions SET state='COMPLETED' WHERE rig='rig4'")
                conn.execute("SELECT set_multi_vm_admission(ARRAY['rig4'])")
                with patch.dict(os.environ, PCG_MULTI_VM_RIGS="rig4"):
                    first, second = list(RIG_SLOTS["rig4"].values())[:2]
                    gpu, other = first.uuid, second.uuid
                    perform_on_device(conn, "rig4", gpu, "advertise", ["on", "multi-vm"])
                    account = conn.execute(
                        "INSERT INTO accounts(username,password) VALUES (%s,'fixture') RETURNING id",
                        (str(uuid4()),),
                    ).fetchone()["id"]
                    booking = uuid4()
                    conn.execute("""INSERT INTO gpu_bookings(id,account_id,rig,gpu,starts_at,ends_at)
                        VALUES (%s,%s,'rig4',%s,now()+interval '10 minutes',now()+interval '70 minutes')""",
                        (booking, account, gpu))
                    self.assertFalse(pearl_restart_allowed(conn, "rig4", gpu))
                    self.assertTrue(pearl_restart_allowed(conn, "rig4", other))
                    conn.execute("UPDATE gpu_bookings SET released_at=now() WHERE id=%s", (booking,))
                    self.assertTrue(pearl_restart_allowed(conn, "rig4", gpu))
                with patch.dict(os.environ, PCG_MULTI_VM_RIGS="rig3"):
                    self.assertFalse(pearl_restart_allowed(conn, "rig3", gpu))

    def test_admits_each_qualified_gpu_and_refuses_legacy_claim_and_active_rollback(self):
        rigs = list(RIG_SLOTS)
        game = (271590, "24129523")
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], row_factory=dict_row) as conn:
            with conn.transaction(force_rollback=True):
                # Earlier tests share this isolated database. Simulate a drain
                # inside the rollback-only transaction.
                conn.execute("UPDATE sessions SET state='COMPLETED' WHERE rig=ANY(%s)", (rigs,))
                conn.execute("SELECT set_multi_vm_admission(%s)", (rigs,))
                with patch.dict(os.environ, PCG_MULTI_VM_RIGS=",".join(rigs), PCG_SCHEDULING_V2="1"):
                    for rig, slots in RIG_SLOTS.items():
                        conn.execute("""INSERT INTO game_library_builds
                            (rig,app_id,build,physical_bytes,sha256,state)
                            VALUES (%s,%s,%s,1,%s,'INSTALLED') ON CONFLICT DO NOTHING""",
                                     (rig, *game, "a" * 64))
                        for bdf, slot in slots.items():
                            account = conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'fixture') RETURNING id",
                                                   (str(uuid4()),)).fetchone()["id"]
                            conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model)
                                VALUES (%s,%s,%s,'Fixture GPU') ON CONFLICT DO NOTHING""", (rig, slot.uuid, bdf))
                            perform_on_device(conn, rig, slot.uuid, "advertise", ["on", "multi-vm"])
                            session = uuid4()
                            if slot.quarantine_reason:
                                worker = conn.execute("SELECT available FROM browser_rigs WHERE rig=%s AND gpu=%s",
                                                      (rig, slot.uuid)).fetchone()
                                self.assertFalse(worker["available"])
                                # Old controllers can still publish a fresh available heartbeat.
                                conn.execute("UPDATE browser_rigs SET available=true WHERE rig=%s AND gpu=%s",
                                             (rig, slot.uuid))
                                quarantined = next(row for row in gpu_inventory(conn)
                                                   if (row["rig"], row["gpu"]) == (rig, slot.uuid))
                                self.assertEqual(quarantined["status"], "quarantined")
                                self.assertFalse(quarantined["bookable"])
                                self.assertFalse(eligible(conn, game[0], rig=rig, gpu=slot.uuid))
                                self.assertFalse(reserve(conn, session, account, rig=rig, gpu=slot.uuid,
                                                         game=game, protected=True))
                                conn.execute("""INSERT INTO sessions(id,account_id,rig,gpu,state)
                                    VALUES (%s,%s,%s,%s,'REQUESTED')""", (session, account, rig, slot.uuid))
                                conn.execute("INSERT INTO browser_streams(session_id) VALUES (%s)", (session,))
                                self.assertIsNone(perform_on_device(conn, rig, slot.uuid, "claim", ["multi-vm"]))
                                self.assertFalse(pearl_restart_allowed(conn, rig, slot.uuid))
                                conn.execute("UPDATE sessions SET state='FAILED' WHERE id=%s", (session,))
                                continue
                            self.assertTrue(reserve(conn, session, account, rig=rig, gpu=slot.uuid, game=game, protected=True))
                            self.assertIsNone(perform_on_device(conn, rig, slot.uuid, "claim", []))
                            self.assertEqual(perform_on_device(conn, rig, slot.uuid, "claim", ["multi-vm"])["id"], session)
                    capacity = catalog_capacity(conn, dict([game]))
                    self.assertEqual(capacity["inventory"], 19)
                    self.assertEqual(capacity["allocated"], 18)
                    with self.assertRaisesRegex(psycopg.Error, "Drain affected rigs"):
                        with conn.transaction():
                            conn.execute("SELECT set_multi_vm_admission(ARRAY[]::text[])")
