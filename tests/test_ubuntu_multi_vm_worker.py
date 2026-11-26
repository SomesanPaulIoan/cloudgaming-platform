import asyncio
from contextlib import nullcontext
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from staging_ubuntu import verify_gaming_isolation
from ubuntu_multi_vm_worker import OnDemandUbuntu


def remote_worker_type():
    path = Path(__file__).resolve().parents[1] / "scripts" / "remote-rig-worker.py"
    spec = importlib.util.spec_from_file_location("remote_rig_worker_for_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Worker


class IsolationGateTests(unittest.TestCase):
    def test_guest_receipt_requires_host_sandbox_and_no_host_vsock_listener(self):
        runtime = SimpleNamespace(process=SimpleNamespace(pid=42))
        with patch("staging_ubuntu.guest_command", return_value="PCG_SESSION_ISOLATED") as guest, \
             patch("staging_ubuntu.Path.read_text", return_value="NoNewPrivs:\t1\nSeccomp:\t2\n") as status, \
             patch("staging_ubuntu.subprocess.check_output", return_value="") as listeners:
            verify_gaming_isolation(runtime)
            listeners.return_value = "unexpected listener"
            with self.assertRaisesRegex(RuntimeError, "listening vsock"):
                verify_gaming_isolation(runtime)
            listeners.return_value = ""
            status.return_value = "NoNewPrivs:\t1\nSeccomp:\t0\n"
            with self.assertRaisesRegex(RuntimeError, "host process restrictions"):
                verify_gaming_isolation(runtime)
            guest.return_value = "PCG_ISOLATION_DENIED: Shared asset became writable"
            with self.assertRaisesRegex(RuntimeError, "Shared asset became writable"):
                verify_gaming_isolation(runtime)


class WorkerDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_distinct_slots_claim_and_start_while_the_other_slot_is_running(self):
        worker_type = remote_worker_type()
        worker = worker_type.__new__(worker_type)
        worker.enabled_slots = {"01", "41"}
        worker.stop = asyncio.Event()
        worker.library_ready = lambda: True
        worker.healthy = lambda slot, gpu: True
        started = set()
        both_started = asyncio.Event()
        sessions = {"gpu1": uuid4(), "gpu2": uuid4()}

        async def launch(slot, gpu, session):
            self.assertEqual(sessions[gpu], session)
            started.add(slot)
            if len(started) == 2:
                both_started.set()
            await asyncio.wait_for(both_started.wait(), timeout=1)
            worker.stop.set()

        worker.multi_vm = SimpleNamespace(settle_pending=AsyncMock(), clean=lambda slot: True, launch=launch,
                                          available=worker.healthy, resume_pearl=AsyncMock())

        async def api(gpu, action, *args):
            if action == "claim":
                return {"id": sessions[gpu]}

        worker.api = api
        await asyncio.wait_for(asyncio.gather(worker.serve_device("01", "gpu1"),
                                             worker.serve_device("41", "gpu2")), timeout=5)
        self.assertEqual(started, {"01", "41"})

    async def test_finalization_retries_only_after_owned_resources_have_been_released(self):
        launcher = OnDemandUbuntu.__new__(OnDemandUbuntu)
        launcher.finish_hardware = Mock(side_effect=RuntimeError("Settlement cannot proceed before cleanup"))
        launcher.worker = SimpleNamespace(api=AsyncMock(side_effect=[OSError("controller unavailable"), None]))
        sid = str(uuid4())
        with TemporaryDirectory() as directory, patch("ubuntu_multi_vm_worker.WORKSPACE", Path(directory)):
            launcher.record_settlement("41", sid, "COMPLETED")
            with self.assertRaisesRegex(RuntimeError, "before cleanup"):
                await launcher.settle_pending("41", "gpu")
            self.assertEqual(launcher.worker.api.call_count, 0)

            launcher.finish_hardware.side_effect = None
            with self.assertRaises(OSError):
                await launcher.settle_pending("41", "gpu")
            self.assertTrue(launcher.settlement("41").is_file())

            await launcher.settle_pending("41", "gpu")
            launcher.worker.api.assert_awaited_with("gpu", "finalize", sid, "COMPLETED")
            self.assertFalse(launcher.settlement("41").exists())

    def test_recovery_resumes_only_when_no_local_lease_owns_the_gpu(self):
        launcher = OnDemandUbuntu.__new__(OnDemandUbuntu)
        device = SimpleNamespace(bdf="0000:41:00.0", journal=Path("pending.json"))
        previous = SimpleNamespace(bdf=device.bdf, egress_session=None)
        launcher.worker = SimpleNamespace(rig="rig4")
        launcher.clean = Mock(return_value=False)
        launcher.device = Mock(return_value=device)
        launcher.own_gpu = Mock(side_effect=lambda _: nullcontext())
        launcher.restore = Mock()
        request = SimpleNamespace(slot=SimpleNamespace(gpu=device.bdf))
        launcher.leases = SimpleNamespace(active=Mock(return_value=[(request, None, "cleaning")]))

        with patch("ubuntu_multi_vm_worker.PilotGPU.recover", return_value=previous):
            with self.assertRaisesRegex(RuntimeError, "before cleanup"):
                launcher.finish_hardware("41")
            launcher.restore.assert_not_called()

            launcher.leases.active.return_value = []
            launcher.clean.side_effect = [False, True]
            launcher.finish_hardware("41")
            launcher.restore.assert_called_once_with(previous)
