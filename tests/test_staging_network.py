import json
from types import SimpleNamespace
import unittest
from uuid import uuid4

from staging_network import IsolatedNetwork


class NetworkTests(unittest.TestCase):
    def test_cleanup_is_scoped_and_refuses_live_guest(self):
        first = IsolatedNetwork(uuid4(), "pm000041000", "pe000041000")
        second = IsolatedNetwork(uuid4(), "pm000081000", "pe000081000")
        calls = []

        def run(args, **kw):
            calls.append(args)
            return SimpleNamespace(stdout=b"41" if args[-1] == second.namespace else b"")

        first.cleanup(run)
        with self.assertRaisesRegex(RuntimeError, "process owns"):
            second.cleanup(run)
        self.assertEqual([args[-1] for args in calls if "delete" in args], [first.namespace])

    def test_verify_rejects_extra_network_path(self):
        network = IsolatedNetwork(uuid4(), "pm000041000", "pe000041000")

        def run(args, **kw):
            names = ["lo", network.media_tap, network.egress_tap, "eth0"]
            return SimpleNamespace(stdout=json.dumps([{"ifname": name} for name in names]))

        with self.assertRaisesRegex(RuntimeError, "Unexpected namespace"):
            network.verify(run)
