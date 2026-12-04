import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


def load_monitor():
    path = Path(__file__).parents[1] / "scripts/external-health-monitor.py"
    spec = importlib.util.spec_from_file_location("external_health_monitor", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExternalMonitorTests(unittest.TestCase):
    def test_three_failures_alert_once_then_recovery_is_sent(self):
        monitor = load_monitor()
        sent = []
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, SMTP_FROM="CloudGaming.ro <alerts@example.test>"):
            state = str(Path(directory) / "state.json")
            common = dict(state_path=state, url="https://example.test/health",
                          recipient="admin@example.test", send_fn=sent.append)
            monitor.check(**common, probe_fn=lambda _: False, now=100)
            monitor.check(**common, probe_fn=lambda _: False, now=110)
            self.assertEqual(sent, [])
            monitor.check(**common, probe_fn=lambda _: False, now=120)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["Subject"],
                             "Eroare critica la cloudgaming.ro backend indisponibil")
            monitor.check(**common, probe_fn=lambda _: False, now=130)
            self.assertEqual(len(sent), 1)
            monitor.check(**common, probe_fn=lambda _: True, now=140)
            self.assertEqual(len(sent), 2)
            self.assertIn("restabilit", sent[1]["Subject"])
            monitor.check(**common, probe_fn=lambda _: True, now=150)
            self.assertEqual(len(sent), 2)


if __name__ == "__main__":
    unittest.main()
