from unittest import TestCase, skipUnless
from uuid import uuid4
import os

from windows_seats import Evidence, Seat, persist_transition, transition


class SeatTests(TestCase):
    def test_fenced_roundtrip_and_recovery(self):
        customer = uuid4()
        cold = Seat()
        maintenance = transition(cold,"MAINTENANCE",0)
        with self.assertRaisesRegex(ValueError,"acknowledgement"):
            transition(maintenance,"IDLE_MINING",1,evidence=Evidence(vfio_owned=True))
        idle = transition(maintenance,"IDLE_MINING",1,evidence=Evidence(vfio_owned=True,pool_accepted=True))
        preparing = transition(idle,"PREPARING_GAME",2,owner=customer,evidence=Evidence(vfio_owned=True))
        with self.assertRaisesRegex(ValueError,"Stale"):
            transition(preparing,"FAILED",2,owner=customer)
        with self.assertRaisesRegex(ValueError,"quiesced GPU"):
            transition(preparing,"GAMING",3,owner=customer,evidence=Evidence(vfio_owned=True,usable_stream=True))
        gaming = transition(preparing,"GAMING",3,owner=customer,evidence=Evidence(
            vfio_owned=True,miner_stopped=True,restart_disabled=True,gpu_idle=True,
            isolated_profile=True,usable_stream=True))
        failed = transition(gaming,"FAILED",4,owner=customer)
        self.assertEqual(failed.owner,customer)
        with self.assertRaises(ValueError):
            transition(failed,"CLEANUP",5,owner=uuid4())
        cleaning = transition(failed,"CLEANUP",5,owner=customer)
        with self.assertRaisesRegex(ValueError,"cleaned"):
            transition(cleaning,"COLD_READY",6,owner=customer,evidence=Evidence(vfio_released=True,host_mining_accepted=True))
        recovered = transition(cleaning,"COLD_READY",6,owner=customer,evidence=Evidence(
            vfio_released=True,host_mining_accepted=True,stream_revoked=True,
            game_stopped=True,saves_checkpointed=True,private_state_discarded=True))
        self.assertEqual(recovered,Seat("COLD_READY",7))

    @skipUnless(os.environ.get("PCG_V2_TEST_DATABASE_URL"),"isolated PostgreSQL required")
    def test_persistence_transaction_and_revision(self):
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(os.environ["PCG_V2_TEST_DATABASE_URL"],row_factory=dict_row) as conn:
            with conn.transaction(force_rollback=True):
                conn.execute("""UPDATE v2_windows_seats SET mode='COLD_READY',session_owner=NULL
                    WHERE rig='rig2' AND slot='01'""")
                row = conn.execute("SELECT revision,mode FROM v2_windows_seats WHERE rig='rig2' AND slot='01'").fetchone()
                self.assertEqual(row["mode"],"COLD_READY")
                changed = persist_transition(conn,"rig2","01","MAINTENANCE",row["revision"])
                self.assertEqual(changed.revision,row["revision"]+1)
                with self.assertRaisesRegex(ValueError,"Stale"):
                    persist_transition(conn,"rig2","01","IDLE_MINING",row["revision"])
                self.assertEqual(conn.execute("SELECT to_mode FROM v2_windows_seat_events WHERE revision=%s",
                                              (changed.revision,)).fetchone()["to_mode"],"MAINTENANCE")
