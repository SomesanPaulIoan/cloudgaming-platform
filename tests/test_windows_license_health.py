import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from windows_warm_runtime import WindowsWarmRuntime


class WindowsLicenseHealthTests(unittest.TestCase):
    def runtime(self, directory):
        runtime = object.__new__(WindowsWarmRuntime)
        runtime.runtime = type("Runtime", (), {"sockets": Path(directory)})()
        runtime.verify_owner = lambda: None
        runtime._license_health = None
        runtime._license_health_at = 0.0
        return runtime

    def test_evaluation_is_fail_closed_and_cached(self):
        with TemporaryDirectory() as directory:
            runtime = self.runtime(directory)
            receipt = json.dumps({
                "code": "WINDOWS_LICENSE_EVALUATION",
                "edition": "Windows(R), EnterpriseSEval edition",
                "status": 5,
                "grace_minutes": 0,
            })
            with patch("windows_warm_runtime.ready_agent") as agent, patch(
                    "windows_warm_runtime.powershell", return_value=receipt) as shell:
                agent.return_value.__enter__.return_value = object()
                first = runtime.health()
                second = runtime.health()
            self.assertFalse(first["ok"])
            self.assertEqual(first["code"], "WINDOWS_LICENSE_EVALUATION")
            self.assertEqual(first["grace_minutes"], 0)
            self.assertEqual(second, first)
            self.assertEqual(shell.call_count, 1)

    def test_full_activated_windows_is_eligible(self):
        with TemporaryDirectory() as directory:
            runtime = self.runtime(directory)
            receipt = json.dumps({
                "code": "WINDOWS_LICENSE_READY",
                "edition": "Windows(R), EnterpriseS edition",
                "status": 1,
                "grace_minutes": 0,
            })
            with patch("windows_warm_runtime.ready_agent") as agent, patch(
                    "windows_warm_runtime.powershell", return_value=receipt):
                agent.return_value.__enter__.return_value = object()
                health = runtime.health()
            self.assertTrue(health["ok"])
            self.assertEqual(health["code"], "WINDOWS_LICENSE_READY")
            self.assertTrue(health["licensed"])
            self.assertFalse(health["activation_required"])

    def test_unactivated_windows_11_pro_is_operational(self):
        with TemporaryDirectory() as directory:
            runtime = self.runtime(directory)
            receipt = json.dumps({
                "code": "WINDOWS_LICENSE_INACTIVE",
                "edition": "Windows(R), Professional edition",
                "status": 5,
                "grace_minutes": 0,
            })
            with patch("windows_warm_runtime.ready_agent") as agent, patch(
                    "windows_warm_runtime.powershell", return_value=receipt):
                agent.return_value.__enter__.return_value = object()
                health = runtime.health()
            self.assertTrue(health["ok"])
            self.assertEqual(health["code"], "WINDOWS_LICENSE_INACTIVE")
            self.assertFalse(health["licensed"])
            self.assertTrue(health["activation_required"])

    def test_agent_probe_failure_never_admits_the_slot(self):
        with TemporaryDirectory() as directory:
            runtime = self.runtime(directory)
            with patch("windows_warm_runtime.ready_agent", side_effect=ConnectionError):
                health = runtime.health()
            self.assertFalse(health["ok"])
            self.assertEqual(health["code"], "WINDOWS_LICENSE_PROBE_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
