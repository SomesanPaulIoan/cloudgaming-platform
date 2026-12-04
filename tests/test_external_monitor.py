import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError


def load_monitor():
    path = Path(__file__).parents[1] / "scripts/external-health-monitor.py"
    spec = importlib.util.spec_from_file_location("external_health_monitor", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExternalMonitorTests(unittest.TestCase):
    def test_http_failure_is_a_probe_result_not_a_crash(self):
        monitor = load_monitor()
        with patch.object(
                monitor, "urlopen",
                side_effect=HTTPError("https://example.test/health", 502, "Bad Gateway", {}, None)):
            self.assertFalse(monitor.probe("https://example.test/health"))

    def test_outage_alerts_even_when_certificate_lookup_fails(self):
        monitor = load_monitor()
        sent = []
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, SMTP_FROM="CloudGaming.ro <alerts@example.test>"):
            common = dict(
                state_path=str(Path(directory) / "state.json"),
                url="https://example.test/health",
                recipient="admin@example.test",
                send_fn=sent.append,
                probe_fn=lambda _: False,
                cert_fn=lambda _: (_ for _ in ()).throw(OSError("offline")),
            )
            for now in (100, 110, 120):
                monitor.check(**common, now=now)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["Subject"],
                         "Eroare critica la cloudgaming.ro backend indisponibil")

    def test_self_test_is_clearly_marked(self):
        monitor = load_monitor()
        sent = []
        with patch.dict(os.environ, SMTP_FROM="CloudGaming.ro <alerts@example.test>"):
            monitor.self_test("admin@example.test", send_fn=sent.append)
        self.assertEqual(sent[0]["Subject"],
                         "Eroare critica la cloudgaming.ro TEST monitor extern")
        self.assertIn("TEST al monitorului", sent[0].get_content())

    def test_three_failures_alert_once_then_recovery_is_sent(self):
        monitor = load_monitor()
        sent = []
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, SMTP_FROM="CloudGaming.ro <alerts@example.test>"):
            state = str(Path(directory) / "state.json")
            common = dict(state_path=state, url="https://example.test/health",
                          recipient="admin@example.test", send_fn=sent.append,
                          cert_fn=lambda _: None)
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

    def test_expiring_certificate_alerts_and_renewal_recovers(self):
        monitor = load_monitor()
        sent = []
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, SMTP_FROM="CloudGaming.ro <alerts@example.test>"):
            common = dict(state_path=str(Path(directory) / "state.json"),
                          url="https://example.test/health",
                          recipient="admin@example.test", send_fn=sent.append,
                          probe_fn=lambda _: True)
            monitor.check(**common, cert_fn=lambda _: 9, now=100)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["Subject"],
                             "Eroare critica la cloudgaming.ro certificat HTTPS expira in 9 zile")
            monitor.check(**common, cert_fn=lambda _: 8, now=110)
            self.assertEqual(len(sent), 1)
            monitor.check(**common, cert_fn=lambda _: 90, now=120)
            self.assertEqual(len(sent), 2)
            self.assertIn("reînnoit", sent[1]["Subject"])


if __name__ == "__main__":
    unittest.main()
