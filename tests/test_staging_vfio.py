import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from staging_vfio import PilotGPU


class VFIORecoveryTests(unittest.TestCase):
    def test_recovery_preserves_the_reviewed_boot_gpu_exception(self):
        with TemporaryDirectory() as temp:
            journal = Path(temp) / "gpu-65.json"
            gpu = PilotGPU("0000:65:00.0", journal, rig="rig1", approved_boot=True)
            gpu.persist()
            restored = PilotGPU.recover(journal, rig="rig1", approved_boot=True)
            self.assertTrue(restored.approved_boot)

    def test_persists_recovery_intent_and_refuses_foreign_device(self):
        with TemporaryDirectory() as temp:
            journal = Path(temp) / "gpu-30.json"
            gpu = PilotGPU("0000:41:00.0", journal)
            gpu.miner_stopped = True
            gpu.detached.append(gpu.devices()[0])
            gpu.persist()
            restored = PilotGPU.recover(journal)
            self.assertTrue(restored.miner_stopped)
            self.assertEqual(restored.detached, [("0000:41:00.0", "nvidia")])
            state = json.loads(journal.read_text())
            state["detached"] = [["0000:81:00.0", "nvidia"]]
            journal.write_text(json.dumps(state))
            with self.assertRaisesRegex(RuntimeError, "Invalid recovery journal"):
                PilotGPU.recover(journal)

    def test_recovery_stays_pending_until_miner_verification_succeeds(self):
        with TemporaryDirectory() as temp:
            journal = Path(temp) / "gpu-30.json"
            gpu = PilotGPU("0000:41:00.0", journal)
            gpu.miner_stopped = True
            gpu.persist()
            verify = Mock(side_effect=RuntimeError("Fresh share not verified"))

            with patch("staging_vfio.subprocess.run"):
                with self.assertRaisesRegex(RuntimeError, "Fresh share not verified"):
                    gpu.restore(verify)
                self.assertTrue(PilotGPU.recover(journal).miner_stopped)

                verify.side_effect = None
                gpu.restore(verify)
                self.assertFalse(PilotGPU.recover(journal).miner_stopped)
