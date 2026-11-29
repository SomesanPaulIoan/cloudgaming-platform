from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import uuid4

from werkzeug.security import generate_password_hash

import scheduling
from app import app, db
from browser_rig import announce
from browser_sessions import ready
from game_vault import PILOT_BUILDS
from lifecycle import transition
from scripts.browser_worker_db import perform_on_device

DSN = os.environ.get("TEST_DATABASE_URL")
ORIGIN = "https://dashboard.example.test"
GAME = 271590


@unittest.skipUnless(DSN, "requires isolated PostgreSQL")
class SchedulingTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, DATABASE_URL=DSN, APP_ORIGIN=ORIGIN,
                         STREAM_ORIGIN=ORIGIN, PCG_BOOKINGS="1", PCG_SCHEDULING_V2="1")
        env.start()
        self.addCleanup(env.stop)
        self.clients = []
        self.accounts = []
        self.rigs = []
        with db() as conn:
            conn.execute(Path("schema.sql").read_text())
            for _ in range(2):
                email = uuid4().hex + "@example.test"
                record = conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at)
                    VALUES (%s,%s,%s,now()) RETURNING id""",
                    (email,generate_password_hash("scheduling-password"),email)).fetchone()
                self.accounts.append(record["id"])
                conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                    VALUES (%s,21600,'CREDIT','fixture',%s)""", (record["id"],uuid4()))
                self.clients.append((app.test_client(), email))
        for client,email in self.clients:
            self.assertEqual(self.post(client, "/api/login", {"email":email,"password":"scheduling-password"}).status_code,200)
        self.clients = [pair[0] for pair in self.clients]
        self.addCleanup(self.clean_rigs)

    def clean_rigs(self):
        with db() as conn:
            for rig, gpu in self.rigs:
                conn.execute("UPDATE sessions SET state='COMPLETED' WHERE rig=%s", (rig,))
                conn.execute("UPDATE browser_rigs SET available=false WHERE rig=%s AND gpu=%s", (rig,gpu))

    def rig(self, model="RTX 5080", group="fixture-equivalent"):
        rig, gpu = f"rig{uuid4().int % 900000 + 100000}", "GPU-"+str(uuid4())
        with db() as conn:
            announce(conn,rig,gpu,available=True)
            conn.execute("UPDATE browser_rigs SET equivalence_group=%s WHERE rig=%s AND gpu=%s",(group,rig,gpu))
            conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model)
                VALUES (%s,%s,'0000:01:00.0',%s)""", (rig,gpu,model))
            conn.execute("""INSERT INTO game_library_builds(rig,app_id,build,physical_bytes,sha256,state)
                VALUES (%s,%s,%s,1,%s,'INSTALLED')""", (rig,GAME,PILOT_BUILDS[GAME],"a"*64))
        self.rigs.append((rig,gpu))
        return rig,gpu

    def post(self, client, route, data):
        return client.post(route,json=data,headers={"Origin":ORIGIN})

    def booking(self, rig, gpu, *, starts=None, flexible=False):
        starts = starts or datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(hours=2)
        return {"rig":rig,"gpu":gpu,"game_app_id":GAME,"request_id":str(uuid4()),
                "starts_at":starts.isoformat(),"ends_at":(starts+timedelta(hours=1)).isoformat(),
                "flexible":flexible}

    def launch(self, rig, gpu):
        payload = {"rig":rig,"gpu":gpu,"game_app_id":GAME,"duration_seconds":3600,"request_id":str(uuid4())}
        response = self.post(self.clients[0],"/api/sessions",payload)
        self.assertEqual(response.status_code,202,response.json)
        self.assertEqual(self.post(self.clients[0],"/api/sessions",payload).json["id"], response.json["id"])
        return response.json["id"]

    def race(self, route, payloads):
        rendezvous = Barrier(2)
        def run(arg):
            client, payload = arg
            rendezvous.wait(timeout=5)
            return self.post(client,route,payload).status_code
        with ThreadPoolExecutor(2) as pool:
            return sorted(pool.map(run,zip(self.clients,payloads)))

    def test_concurrent_bookings_and_buffer(self):
        rig,gpu = self.rig()
        one = self.booking(rig,gpu)
        two = {**one,"request_id":str(uuid4())}
        self.assertEqual(self.race("/api/bookings",[one,two]),[201,409])
        edge = datetime.fromisoformat(one["ends_at"])
        self.assertEqual(self.post(self.clients[0],"/api/bookings",self.booking(rig,gpu,starts=edge+timedelta(minutes=4))).status_code,409)
        self.assertEqual(self.post(self.clients[0],"/api/bookings",self.booking(rig,gpu,starts=edge+timedelta(minutes=5))).status_code,201)

    def test_model_booking_allocates_distinct_slots_and_rejects_stale_selection(self):
        first, first_gpu = self.rig(model="RTX 4080")
        second, second_gpu = self.rig(model="NVIDIA GeForce RTX 4080 SUPER")
        self.rig(model="RTX 4090")
        one = self.booking(first, first_gpu)
        for key in ("rig", "gpu", "flexible"):
            one.pop(key)
        one["gpu_model"] = "RTX 4080"
        two = {**one, "request_id":str(uuid4())}
        self.assertEqual(self.race("/api/bookings",[one,two]),[201,201])
        self.assertEqual(self.post(self.clients[0],"/api/bookings",one).status_code,200)
        third = {**one, "request_id":str(uuid4())}
        self.assertEqual(self.post(self.clients[0],"/api/bookings",third).status_code,409)
        with db() as conn:
            booked = conn.execute("SELECT gpu,flexible FROM gpu_bookings WHERE id=ANY(%s::uuid[])",
                                  ([one["request_id"],two["request_id"]],)).fetchall()
        self.assertEqual({item["gpu"] for item in booked},{first_gpu,second_gpu})
        self.assertTrue(all(item["flexible"] for item in booked))

    def test_half_hour_booking_debits_time_once(self):
        rig, gpu = self.rig()
        client = self.clients[0]
        payload = self.booking(rig, gpu)
        start = datetime.fromisoformat(payload["starts_at"])
        options = client.get("/api/scheduling/options", query_string={
            "game": GAME, "starts": payload["starts_at"], "seconds": "1800"
        })
        self.assertEqual(options.status_code, 200)
        self.assertEqual(options.json[0]["gpu"], gpu)
        payload["ends_at"] = (start + timedelta(minutes=30)).isoformat()
        response = self.post(client, "/api/bookings", payload)
        self.assertEqual(response.status_code, 201, response.json)
        self.assertEqual(response.json["seconds"], 1800)
        self.assertEqual(self.post(client, "/api/bookings", payload).status_code, 200)
        with db() as conn:
            self.assertEqual(scheduling.balance(conn, self.accounts[0]), 19800)

    def test_walk_in_automatically_allocates_without_gpu_preference(self):
        rig, gpu = self.rig()
        client = self.clients[0]
        payload = {"game_app_id": GAME, "duration_seconds": 1800, "request_id": str(uuid4())}
        response = self.post(client, "/api/sessions", payload)
        self.assertEqual(response.status_code, 202, response.json)
        with db() as conn:
            allocation = conn.execute("SELECT rig,gpu FROM sessions WHERE id=%s",
                                      (response.json["id"],)).fetchone()
        self.assertEqual(allocation, {"rig": rig, "gpu": gpu})
        self.assertEqual(self.post(client, "/api/sessions", payload).json["id"], response.json["id"])

    def test_walk_in_can_use_entire_balance_below_thirty_minutes(self):
        rig, gpu = self.rig()
        remaining = 29 * 60 + 17
        with db() as conn:
            conn.execute("UPDATE ledger SET delta=%s WHERE account_id=%s", (remaining, self.accounts[0]))
        options = self.clients[0].get(f"/api/scheduling/options?game={GAME}&exact=1").json
        candidate = next(row for row in options if row["gpu"] == gpu)
        self.assertEqual(candidate["max_seconds"], remaining)
        payload = {"game_app_id":GAME, "gpu_model":"RTX 5080", "all_time":True,
                   "duration_seconds":remaining-1, "request_id":str(uuid4())}
        self.assertEqual(self.post(self.clients[0],"/api/sessions",payload).status_code,409)
        payload["duration_seconds"] = remaining
        response = self.post(self.clients[0],"/api/sessions",payload)
        self.assertEqual(response.status_code,202,response.json)
        with db() as conn:
            row = conn.execute("SELECT planned_seconds,gpu FROM sessions WHERE id=%s",
                               (response.json["id"],)).fetchone()
            self.assertEqual(row, {"planned_seconds":remaining,"gpu":gpu})

    def test_booking_uses_exact_remaining_seconds_and_deducts_once(self):
        remaining = 119 * 60 + 11
        rig, gpu = self.rig()
        with db() as conn:
            conn.execute("UPDATE ledger SET delta=%s WHERE account_id=%s", (remaining, self.accounts[0]))
        payload = self.booking(rig,gpu)
        start = datetime.fromisoformat(payload["starts_at"])
        payload.update(ends_at=(start+timedelta(seconds=remaining)).isoformat(), all_time=True)
        url = "/api/scheduling/options"
        query = {"game":GAME, "starts":payload["starts_at"], "seconds":remaining, "all_time":1}
        self.assertEqual(self.clients[0].get(url,query_string={**query,"seconds":remaining-1}).status_code,409)
        options = self.clients[0].get(url,query_string=query)
        self.assertEqual(options.status_code,200)
        self.assertIn(gpu,{row["gpu"] for row in options.json})
        self.assertEqual(self.post(self.clients[0],"/api/bookings",payload).status_code,201)
        self.assertEqual(self.post(self.clients[0],"/api/bookings",payload).status_code,200)
        with db() as conn:
            self.assertEqual(scheduling.balance(conn,self.accounts[0]),0)
            booking = conn.execute("SELECT ends_at-starts_at AS duration FROM gpu_bookings WHERE id=%s",
                                   (payload["request_id"],)).fetchone()
            self.assertEqual(booking["duration"],timedelta(seconds=remaining))

    def test_walk_in_model_checks_duration_and_refuses_other_models(self):
        rig, gpu = self.rig(model="RTX 5080")
        self.rig(model="RTX 4090")
        starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(minutes=50)
        self.assertEqual(self.post(self.clients[1],"/api/bookings",self.booking(rig,gpu,starts=starts)).status_code,201)
        options = self.clients[0].get(f"/api/scheduling/options?game={GAME}").json
        self.assertEqual(next(row for row in options if row["gpu"]==gpu)["max_minutes"],30)
        payload = {"game_app_id":GAME,"gpu_model":"RTX 5080","duration_seconds":3600,"request_id":str(uuid4())}
        self.assertEqual(self.post(self.clients[0],"/api/sessions",payload).status_code,409)
        payload["duration_seconds"] = 1800
        response = self.post(self.clients[0],"/api/sessions",payload)
        self.assertEqual(response.status_code,202,response.json)
        with db() as conn:
            self.assertEqual(conn.execute("SELECT gpu FROM sessions WHERE id=%s",
                                          (response.json["id"],)).fetchone()["gpu"],gpu)

    def test_concurrent_walk_in_excludes_overlapping_booking(self):
        rig,gpu = self.rig()
        one = {"rig":rig,"gpu":gpu,"game_app_id":GAME,"duration_seconds":3600,"request_id":str(uuid4())}
        two = {**one,"request_id":str(uuid4())}
        self.assertEqual(self.race("/api/sessions",[one,two]),[202,409])
        starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(minutes=30)
        self.assertEqual(self.post(self.clients[1],"/api/bookings",self.booking(rig,gpu,starts=starts)).status_code,409)

    def test_walk_in_duration_reserves_boot_allowance_and_turnover(self):
        rig, gpu = self.rig()
        starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(hours=2)
        booking = self.booking(rig, gpu, starts=starts)
        self.assertEqual(self.post(self.clients[1], "/api/bookings", booking).status_code, 201)
        with db() as conn:
            for lead, maximum in ((timedelta(minutes=70), 60),
                                  (timedelta(minutes=70, seconds=-1), 30),
                                  (timedelta(minutes=40, seconds=-1), None)):
                options = scheduling.walk_in_options(conn, self.accounts[0], GAME, current=starts-lead)
                slot = next((row for row in options if row["gpu"] == gpu), None)
                self.assertEqual(slot["max_minutes"] if slot else None, maximum)
                if slot:
                    self.assertEqual(slot["available_until"], starts-timedelta(minutes=5))

    @unittest.skipUnless(os.environ.get("TEST_MULTI_VM_RIG4"), "requires the Rig 4 admission migration")
    def test_rig4_admits_distinct_gpus_and_reuses_only_released_slot(self):
        rig = "rig4"
        gpu_a, gpu_b = ("GPU-" + str(uuid4()) for _ in range(2))
        with db() as conn:
            for gpu, bdf in ((gpu_a, "0000:01:00.0"), (gpu_b, "0000:41:00.0")):
                announce(conn, rig, gpu, available=True)
                conn.execute("""INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model)
                    VALUES (%s,%s,%s,'RTX 5080')""", (rig, gpu, bdf))
                self.rigs.append((rig, gpu))
            conn.execute("""INSERT INTO game_library_builds(rig,app_id,build,physical_bytes,sha256,state)
                VALUES (%s,%s,%s,1,%s,'INSTALLED') ON CONFLICT DO NOTHING""",
                (rig, GAME, PILOT_BUILDS[GAME], "a" * 64))

        def request(gpu):
            return {"rig": rig, "gpu": gpu, "game_app_id": GAME, "duration_seconds": 3600,
                    "request_id": str(uuid4())}

        with patch.dict(os.environ, PCG_MULTI_VM_RIGS=rig):
            self.assertEqual(self.race("/api/sessions", [request(gpu_a), request(gpu_b)]), [202, 202])
            with db() as conn:
                active = {row["gpu"]: row["id"] for row in conn.execute(
                    "SELECT id,gpu FROM sessions WHERE rig=%s AND state='REQUESTED'", (rig,))}
            self.assertEqual(set(active), {gpu_a, gpu_b})
            self.assertEqual(self.post(self.clients[0], f"/api/sessions/{active[gpu_a]}/stop", {}).status_code, 200)
            self.assertEqual(self.post(self.clients[0], "/api/sessions", request(gpu_b)).status_code, 409)
            self.assertEqual(self.post(self.clients[0], "/api/sessions", request(gpu_a)).status_code, 202)
            booking_a = self.booking(rig, gpu_a)
            booking_b = {**booking_a, "gpu": gpu_b, "request_id": str(uuid4())}
            self.assertEqual(self.race("/api/bookings", [booking_a, booking_b]), [201, 201])
            edge = datetime.fromisoformat(booking_a["ends_at"]) + timedelta(minutes=4)
            conflict = self.booking(rig, gpu_a, starts=edge)
            self.assertEqual(self.post(self.clients[1], "/api/bookings", conflict).status_code, 409)
            # Switching on independent GPUs does not require changing the
            # deployed minimum booking duration or legacy booking contract.
            with patch.dict(os.environ, PCG_SCHEDULING_V2="0"):
                start = datetime.fromisoformat(booking_a["starts_at"]) + timedelta(hours=2)
                legacy_a = self.booking(rig, gpu_a, starts=start)
                legacy_a["ends_at"] = (start + timedelta(minutes=30)).isoformat()
                legacy_b = {**legacy_a, "gpu": gpu_b, "request_id": str(uuid4())}
                self.assertEqual(self.race("/api/bookings", [legacy_a, legacy_b]), [201, 201])
            with db() as conn:
                balances = conn.execute("""SELECT sum(delta) AS seconds FROM ledger
                    WHERE account_id=ANY(%s) GROUP BY account_id""", (self.accounts,)).fetchall()
            self.assertEqual([row["seconds"] for row in balances], [16200, 16200])

    def test_preboot_has_one_claim_and_no_access_before_start(self):
        rig,gpu = self.rig()
        payload = self.booking(rig,gpu)
        self.assertEqual(self.post(self.clients[0],"/api/bookings",payload).status_code,201)
        early = datetime.fromisoformat(payload["starts_at"]) - timedelta(minutes=5, seconds=1)
        with patch("scheduling.now", return_value=early), db() as conn:
            self.assertIsNone(perform_on_device(conn,rig,gpu,"claim",[]))
        with db() as conn:
            conn.execute("""UPDATE gpu_bookings SET starts_at=now()+interval '3 minutes',ends_at=now()+interval '63 minutes'
                WHERE id=%s""", (payload["request_id"],))
        with db() as conn:
            claimed = perform_on_device(conn,rig,gpu,"claim",[])
        with db() as conn:
            self.assertIsNone(perform_on_device(conn,rig,gpu,"claim",[]))
            session = claimed["id"]
            conn.execute("UPDATE sessions SET state='PREPARING_STREAM' WHERE id=%s",(session,))
            perform_on_device(conn,rig,gpu,"advance",[str(session),"READY"])
            self.assertIsNone(ready(conn,session,self.accounts[0]))
        stop = f"/api/sessions/{session}/stop"
        self.assertEqual(self.post(self.clients[1],stop,{}).status_code,404)
        walk_in = {"rig":rig, "gpu":gpu, "game_app_id":GAME,
                   "duration_seconds":1800, "request_id":str(uuid4())}
        self.assertEqual(self.post(self.clients[1], "/api/sessions", walk_in).status_code, 409)
        self.assertEqual(self.post(self.clients[0],stop,{}).status_code,200)
        with db() as conn:
            self.assertFalse(conn.execute("SELECT released_at IS NOT NULL AS released FROM gpu_bookings WHERE id=%s",
                                         (payload["request_id"],)).fetchone()["released"])
            perform_on_device(conn,rig,gpu,"finalize",[str(session),"COMPLETED"])
            self.assertTrue(conn.execute("SELECT released_at IS NOT NULL AS released FROM gpu_bookings WHERE id=%s",
                                         (payload["request_id"],)).fetchone()["released"])
            self.assertEqual(conn.execute("SELECT billed FROM sessions WHERE id=%s",(session,)).fetchone()["billed"],0)
        starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(minutes=25)
        self.assertEqual(self.post(self.clients[1],"/api/bookings",self.booking(rig,gpu,starts=starts)).status_code,201)

    def test_worker_recovery_preserves_preparing_booking_and_releases_after_voluntary_cleanup(self):
        rig, gpu = self.rig()
        booking = self.booking(rig, gpu)
        self.assertEqual(self.post(self.clients[0], "/api/bookings", booking).status_code, 201)
        with db() as conn:
            conn.execute("""UPDATE gpu_bookings SET starts_at=now()+interval '3 minutes',
                         ends_at=now()+interval '63 minutes' WHERE id=%s""", (booking["request_id"],))
            first = perform_on_device(conn, rig, gpu, "claim", [])["id"]
        with db() as conn:
            self.assertEqual(perform_on_device(conn, rig, gpu, "recover-idle", []), 1)
            retry = perform_on_device(conn, rig, gpu, "claim", [])
            self.assertNotEqual(retry["id"], first)
            self.assertEqual(str(retry["booking_id"]), booking["request_id"])
            self.assertIsNone(perform_on_device(conn, rig, gpu, "claim", []))
        self.assertEqual(self.post(self.clients[0], f"/api/sessions/{retry['id']}/stop", {}).status_code, 200)
        with db() as conn:
            transition(conn, retry["id"], "CLEANING")
        with db() as conn:
            self.assertEqual(perform_on_device(conn, rig, gpu, "recover-idle", []), 1)
            self.assertIsNone(perform_on_device(conn, rig, gpu, "claim", []))
            rows = conn.execute("SELECT state,billed FROM sessions WHERE booking_id=%s",
                                (booking["request_id"],)).fetchall()
            self.assertEqual(rows, [{"state":"FAILED","billed":0}]*2)
            self.assertIsNotNone(conn.execute("SELECT released_at FROM gpu_bookings WHERE id=%s",
                                              (booking["request_id"],)).fetchone()["released_at"])
            self.assertEqual(scheduling.balance(conn, self.accounts[0]), 18000)

    def test_extend_idempotent_and_voluntary_charge(self):
        rig,gpu = self.rig()
        session = self.launch(rig,gpu)
        with db() as conn:
            conn.execute("UPDATE sessions SET state='PREPARING_STREAM' WHERE id=%s",(session,))
            perform_on_device(conn,rig,gpu,"advance",[session,"READY"])
            conn.execute("UPDATE sessions SET ready_at=now()-interval '40 minutes' WHERE id=%s",(session,))
        route = f"/api/sessions/{session}/extend"
        body = {"duration_seconds":1800,"request_id":str(uuid4())}
        result = self.post(self.clients[0],route,body)
        self.assertEqual(result.status_code,200,result.json)
        self.assertEqual(self.post(self.clients[0],route,body).json,result.json)
        self.assertEqual(self.post(self.clients[0],f"/api/sessions/{session}/stop",{}).status_code,200)
        with db() as conn:
            perform_on_device(conn,rig,gpu,"finalize",[session,"COMPLETED"])
            self.assertEqual(conn.execute("SELECT billed FROM sessions WHERE id=%s",(session,)).fetchone()["billed"],2400)

    def test_relocation_requires_equivalent_hardware_and_preserves_booking(self):
        rig,gpu = self.rig()
        other,alternate = self.rig(model="RTX 4090")
        session = self.launch(rig,gpu)
        with db() as conn:
            conn.execute("UPDATE sessions SET state='PREPARING_STREAM' WHERE id=%s",(session,))
            perform_on_device(conn,rig,gpu,"advance",[session,"READY"])
        starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(minutes=70)
        booking = self.booking(rig,gpu,starts=starts,flexible=True)
        self.assertEqual(self.post(self.clients[1],"/api/bookings",booking).status_code,201)
        payload = {"duration_seconds":1800,"request_id":str(uuid4())}
        route = f"/api/sessions/{session}/extend"
        self.assertEqual(self.post(self.clients[0],route,payload).status_code,409)
        with db() as conn:
            self.assertEqual(conn.execute("SELECT rig FROM gpu_bookings WHERE id=%s",(booking["request_id"],)).fetchone()["rig"],rig)
            conn.execute("UPDATE gpu_inventory SET model='RTX 5080' WHERE rig=%s",(other,))
        result = self.post(self.clients[0],route,payload)
        self.assertEqual(result.status_code,200,result.json)
        self.assertEqual(self.post(self.clients[1],"/api/bookings",booking).status_code,200)
        with db() as conn:
            found = conn.execute("SELECT rig,gpu,starts_at,ends_at FROM gpu_bookings WHERE id=%s",
                                 (booking["request_id"],)).fetchone()
            self.assertEqual((found["rig"],found["gpu"]),(other,alternate))
            self.assertEqual(found["starts_at"],starts)
            self.assertEqual(found["ends_at"],starts+timedelta(hours=1))

    def test_relocation_races_with_reservation_on_alternate(self):
        rig,gpu = self.rig()
        target,alternate = self.rig()
        session = self.launch(rig,gpu)
        with db() as conn:
            conn.execute("UPDATE sessions SET state='PREPARING_STREAM' WHERE id=%s",(session,))
            perform_on_device(conn,rig,gpu,"advance",[session,"READY"])
        starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(minutes=70)
        booking = self.booking(rig,gpu,starts=starts,flexible=True)
        self.assertEqual(self.post(self.clients[1],"/api/bookings",booking).status_code,201)
        rendezvous = Barrier(2)

        def extend():
            rendezvous.wait(timeout=5)
            return self.post(self.clients[0],f"/api/sessions/{session}/extend",
                             {"duration_seconds":1800,"request_id":str(uuid4())}).status_code

        alt_email = uuid4().hex + "@example.test"
        third = app.test_client()
        with db() as conn:
            account = conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at)
                VALUES (%s,%s,%s,now()) RETURNING id""",
                (alt_email,generate_password_hash("scheduling-password"),alt_email)).fetchone()["id"]
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,7200,'CREDIT','fixture',%s)""", (account,uuid4()))
        self.assertEqual(self.post(third,"/api/login",{"email":alt_email,"password":"scheduling-password"}).status_code,200)
        def compete():
            rendezvous.wait(timeout=5)
            return self.post(third,"/api/bookings",self.booking(target,alternate,starts=starts)).status_code
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.submit(extend), pool.submit(compete)
            self.assertIn((first.result(),second.result()),{(200,409),(409,201)})
        with db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM gpu_bookings WHERE rig=%s",(target,)).fetchone()["n"],1)

    @unittest.skipUnless(os.environ.get("TEST_MULTI_VM_RIG4"), "requires the Rig 4 admission migration")
    def test_relocation_can_use_equivalent_gpu_on_same_multi_vm_rig(self):
        rig = "rig4"
        source, alternate = ("GPU-" + str(uuid4()) for _ in range(2))
        with db() as conn:
            for gpu, bdf in ((source, "0000:03:00.0"), (alternate, "0000:04:00.0")):
                announce(conn, rig, gpu, available=True)
                conn.execute("UPDATE browser_rigs SET equivalence_group='same-rig-test' WHERE rig=%s AND gpu=%s",
                             (rig, gpu))
                conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES (%s,%s,%s,'RTX 4090')",
                             (rig, gpu, bdf))
                self.rigs.append((rig, gpu))
            conn.execute("""INSERT INTO game_library_builds(rig,app_id,build,physical_bytes,sha256,state)
                VALUES (%s,%s,%s,1,%s,'INSTALLED') ON CONFLICT DO NOTHING""",
                (rig, GAME, PILOT_BUILDS[GAME], "a"*64))
        with patch.dict(os.environ, PCG_MULTI_VM_RIGS=rig):
            session = self.launch(rig, source)
            with db() as conn:
                conn.execute("UPDATE sessions SET state='PREPARING_STREAM' WHERE id=%s", (session,))
                perform_on_device(conn, rig, source, "advance", [session, "READY"])
            starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(minutes=70)
            booking = self.booking(rig, source, starts=starts, flexible=True)
            self.assertEqual(self.post(self.clients[1], "/api/bookings", booking).status_code, 201)
            response = self.post(self.clients[0], f"/api/sessions/{session}/extend",
                                 {"duration_seconds":1800,"request_id":str(uuid4())})
            self.assertEqual(response.status_code, 200, response.json)
            with db() as conn:
                moved = conn.execute("SELECT gpu,starts_at,ends_at FROM gpu_bookings WHERE id=%s",
                                     (booking["request_id"],)).fetchone()
                self.assertEqual((moved["gpu"], moved["starts_at"], moved["ends_at"]),
                                 (alternate, starts, starts+timedelta(hours=1)))
                self.assertEqual(conn.execute("SELECT gpu FROM sessions WHERE id=%s",
                                              (session,)).fetchone()["gpu"], source)

    @unittest.skipUnless(os.environ.get("TEST_MULTI_VM_RIG4"), "requires fleet admission")
    def test_cross_rig_replacement_preserves_disk_and_exact_installed_build(self):
        source, alternative = ("GPU-" + str(uuid4()) for _ in range(2))
        with db() as conn:
            conn.execute("SELECT set_multi_vm_admission(ARRAY['rig3','rig4'])")
            for rig, gpu in (("rig3", source), ("rig4", alternative)):
                announce(conn, rig, gpu, available=True)
                conn.execute("UPDATE browser_rigs SET equivalence_group='cross-rig-test' WHERE rig=%s AND gpu=%s",
                             (rig, gpu))
                conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES (%s,%s,%s,'RTX 5080')",
                             (rig, gpu, "0000:17:00.0"))
                conn.execute("""INSERT INTO game_library_builds(rig,app_id,build,physical_bytes,sha256,state)
                    VALUES (%s,%s,%s,1,%s,'INSTALLED') ON CONFLICT DO NOTHING""",
                    (rig, GAME, PILOT_BUILDS[GAME], "a"*64))
                self.rigs.append((rig, gpu))
        with patch.dict(os.environ, PCG_MULTI_VM_RIGS="rig3,rig4"):
            try:
                self.assertFalse(scheduling.replacement_capacity("rig4", "rig3"))
                session = self.launch("rig3", source)
                with db() as conn:
                    conn.execute("UPDATE sessions SET state='PREPARING_STREAM' WHERE id=%s", (session,))
                    perform_on_device(conn, "rig3", source, "advance", [session, "READY"])
                    conn.execute("UPDATE game_library_builds SET sha256=%s WHERE rig='rig3' AND app_id=%s",
                                 ("b"*64, GAME))
                starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(minutes=70)
                booking = self.booking("rig3", source, starts=starts, flexible=True)
                self.assertEqual(self.post(self.clients[1], "/api/bookings", booking).status_code, 201)
                route = f"/api/sessions/{session}/extend"
                extension = {"duration_seconds":1800,"request_id":str(uuid4())}
                self.assertEqual(self.post(self.clients[0], route, extension).status_code, 409)
                with db() as conn:
                    conn.execute("UPDATE game_library_builds SET sha256=%s WHERE rig='rig3' AND app_id=%s",
                                 ("a"*64, GAME))
                self.assertEqual(self.post(self.clients[0], route, extension).status_code, 200)
                with db() as conn:
                    row = conn.execute("SELECT rig,gpu,starts_at,ends_at FROM gpu_bookings WHERE id=%s",
                                       (booking["request_id"],)).fetchone()
                    self.assertEqual((row["rig"], row["gpu"], row["starts_at"], row["ends_at"]),
                                     ("rig4", alternative, starts, starts+timedelta(hours=1)))
                    self.assertEqual(conn.execute("SELECT rig,gpu FROM sessions WHERE id=%s",
                                                  (session,)).fetchone(), {"rig":"rig3","gpu":source})
            finally:
                self.clean_rigs()
                with db() as conn:
                    conn.execute("SELECT set_multi_vm_admission(ARRAY['rig4'])")

    def test_offline_gpu_unavailable_and_stale_queued_session_released(self):
        from browser_sessions import reap

        rig,gpu = self.rig()
        with db() as conn:
            conn.execute("UPDATE browser_rigs SET heartbeat=now()-interval '1 minute' WHERE rig=%s",(rig,))
        payload = self.booking(rig,gpu)
        self.assertEqual(self.post(self.clients[0],"/api/bookings",payload).status_code,409)
        with db() as conn:
            announce(conn,rig,gpu,available=True)
        session = self.launch(rig,gpu)
        with db() as conn:
            conn.execute("UPDATE sessions SET requested_at=now()-interval '6 minutes' WHERE id=%s",(session,))
            reap(conn)
            value=conn.execute("SELECT state,billed FROM sessions WHERE id=%s",(session,)).fetchone()
            self.assertEqual(value,{"state":"FAILED","billed":0})
            self.assertIsNone(perform_on_device(conn,rig,gpu,"claim",[]))

    def test_relocation_rolls_back_when_later_booking_is_fixed(self):
        rig,gpu = self.rig()
        self.rig()
        session = self.launch(rig,gpu)
        with db() as conn:
            conn.execute("UPDATE sessions SET state='PREPARING_STREAM' WHERE id=%s",(session,))
            perform_on_device(conn,rig,gpu,"advance",[session,"READY"])
        starts = datetime.now(timezone.utc).replace(second=0,microsecond=0)+timedelta(minutes=70)
        first = self.booking(rig,gpu,starts=starts,flexible=True)
        fixed = self.booking(rig,gpu,starts=starts+timedelta(minutes=65))
        for payload in (first,fixed):
            self.assertEqual(self.post(self.clients[1],"/api/bookings",payload).status_code,201)
        response = self.post(self.clients[0],f"/api/sessions/{session}/extend",
                             {"duration_seconds":7200,"request_id":str(uuid4())})
        self.assertEqual(response.status_code,409)
        with db() as conn:
            self.assertEqual(conn.execute("SELECT rig FROM gpu_bookings WHERE id=%s",(first["request_id"],)).fetchone()["rig"],rig)
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM booking_events WHERE booking_id=%s AND event='REALLOCATED'",
                                          (first["request_id"],)).fetchone()["n"],0)
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM session_extensions WHERE session_id=%s",
                                          (session,)).fetchone()["n"],0)

    def test_wallet_expiry_does_not_bill_buffer_or_cleanup(self):
        from browser_sessions import reap

        rig,gpu = self.rig()
        session = self.launch(rig,gpu)
        with db() as conn:
            conn.execute("UPDATE sessions SET state='PREPARING_STREAM' WHERE id=%s",(session,))
            perform_on_device(conn,rig,gpu,"advance",[session,"READY"])
            conn.execute("UPDATE sessions SET ready_at=now()-interval '3 minutes' WHERE id=%s",(session,))
            conn.execute("UPDATE browser_streams SET last_seen=now() WHERE session_id=%s",(session,))
            conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
                VALUES (%s,-21480,'ADJUSTMENT','fixture',%s)""",(self.accounts[0],uuid4()))
            reap(conn)
            self.assertEqual(conn.execute("SELECT state FROM sessions WHERE id=%s",(session,)).fetchone()["state"],"STOPPING")
            self.assertEqual(perform_on_device(conn,rig,gpu,"finalize",[session,"COMPLETED"]),120)
            self.assertEqual(perform_on_device(conn,rig,gpu,"finalize",[session,"COMPLETED"]),120)

    def test_voluntary_stop_before_worker_claim_releases_without_charge(self):
        rig,gpu = self.rig()
        session = self.launch(rig,gpu)
        path = f"/api/sessions/{session}/stop"
        for _ in range(2):
            self.assertEqual(self.post(self.clients[0],path,{}).status_code,200)
        with db() as conn:
            self.assertEqual(conn.execute("SELECT state,billed FROM sessions WHERE id=%s",(session,)).fetchone(),
                             {"state":"COMPLETED","billed":0})
            self.assertIsNone(perform_on_device(conn,rig,gpu,"claim",[]))

    def test_failed_preparation_can_retry_on_certified_equivalent(self):
        rig,gpu = self.rig()
        alternate_rig,alternate_gpu = self.rig()
        payload = self.booking(rig,gpu,flexible=True)
        self.assertEqual(self.post(self.clients[0],"/api/bookings",payload).status_code,201)
        with db() as conn:
            conn.execute("""UPDATE gpu_bookings SET starts_at=now()+interval '3 minutes',
                ends_at=now()+interval '63 minutes' WHERE id=%s""",(payload["request_id"],))
            original=perform_on_device(conn,rig,gpu,"claim",[])
            self.assertIsNone(perform_on_device(conn,alternate_rig,alternate_gpu,"claim",[]))
            perform_on_device(conn,rig,gpu,"finalize",[str(original["id"]),"FAILED"])
        with db() as conn:
            retry=perform_on_device(conn,alternate_rig,alternate_gpu,"claim",[])
            self.assertEqual(str(retry["booking_id"]),payload["request_id"])
            self.assertNotEqual(retry["id"],original["id"])
            self.assertIsNone(perform_on_device(conn,rig,gpu,"claim",[]))
            self.assertEqual(conn.execute("""SELECT count(*) AS n FROM ledger WHERE account_id=%s
                AND request_id=%s AND delta=-3600""",(self.accounts[0],payload["request_id"])).fetchone()["n"],1)

    def test_database_rejects_second_active_gpu_on_same_rig(self):
        from psycopg.errors import UniqueViolation

        rig, gpu = self.rig()
        with db() as conn:
            guard = conn.execute("SELECT to_regclass('scheduling_active_rig') AS name").fetchone()
            self.assertIsNotNone(guard["name"], "apply scheduling-v2-exclusion.sql to the isolated test database")
        self.launch(rig, gpu)
        with self.assertRaises(UniqueViolation) as conflict, db() as conn:
            conn.execute("""INSERT INTO sessions(id,account_id,rig,gpu,state)
                VALUES (%s,%s,%s,%s,'ALLOCATING')""",
                (uuid4(), self.accounts[1], rig, "GPU-" + str(uuid4())))
        self.assertEqual(conflict.exception.diag.constraint_name, "scheduling_active_rig")
