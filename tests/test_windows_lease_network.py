from io import BytesIO
from types import SimpleNamespace
from unittest import TestCase

from windows_lease_network import SignalingHandler


class WindowsLeaseNetworkTests(TestCase):
    def test_whip_created_response_has_resource_location(self):
        handler = object.__new__(SignalingHandler)
        handler.server = SimpleNamespace(prefix="/capability/")
        handler.wfile = BytesIO()
        headers = []
        statuses = []
        handler.send_response = statuses.append
        handler.send_header = lambda name, value: headers.append((name, value))
        handler.end_headers = lambda: None

        handler.respond(201, b"v=0\r\n")

        self.assertEqual(statuses, [201])
        self.assertIn(("Location", "/capability/resource"), headers)
        self.assertEqual(handler.wfile.getvalue(), b"v=0\r\n")
