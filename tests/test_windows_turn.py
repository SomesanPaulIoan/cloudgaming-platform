from base64 import b64encode
from hashlib import sha1
import hmac
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

import windows_turn


SESSION = UUID("11111111-2222-3333-4444-555555555555")
SECRET = b"0123456789abcdef0123456789abcdef"


class WindowsTurnTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.secret = Path(self.directory.name) / "turn-secret"
        self.secret.write_text(SECRET.decode("ascii"))
        self.secret.chmod(0o600)
        self.environment = patch.dict(os.environ, {
            "PCG_WINDOWS_TURN_SECRET_FILE": str(self.secret),
            "PCG_WINDOWS_CUSTOMER_STUN": "stun:31.97.46.227:27049",
        }, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.addCleanup(self.directory.cleanup)

    def test_ice_servers_use_short_lived_hmac_credentials(self):
        servers = windows_turn.ice_servers(SESSION, now=1_800_000_000)
        self.assertEqual(servers[0], {"urls": "stun:31.97.46.227:3478"})
        turn = servers[1]
        username = "1800000600:" + str(SESSION)
        expected = b64encode(hmac.new(SECRET, username.encode("ascii"), sha1).digest()).decode()
        self.assertEqual(turn["username"], username)
        self.assertEqual(turn["credential"], expected)
        self.assertEqual(turn["urls"], [
            "turn:31.97.46.227:27050?transport=udp",
            "turn:31.97.46.227:27050?transport=tcp",
        ])

    def test_media_endpoints_allow_direct_and_turn_but_not_arbitrary_hosts(self):
        sdp = """v=0
a=candidate:1 1 udp 100 8.8.8.8 50001 typ srflx
a=candidate:2 1 udp 100 31.97.46.227 49205 typ relay
a=candidate:3 1 udp 100 1.1.1.1 50002 typ host
"""
        self.assertEqual(windows_turn.media_endpoints(sdp, "8.8.8.8"), (
            ("31.97.46.227", 49205),
            ("8.8.8.8", 50001),
        ))

    def test_lan_does_not_enable_turn(self):
        sdp = "v=0\na=candidate:1 1 udp 100 31.97.46.227 49205 typ relay\n"
        with self.assertRaisesRegex(ValueError, "authorized"):
            windows_turn.media_endpoints(sdp, "8.8.8.8", lan=True)

    def test_direct_mode_omits_turn_until_fallback_is_requested(self):
        servers = windows_turn.ice_servers(SESSION, now=1_800_000_000, turn=False)
        self.assertEqual(servers, [{"urls": "stun:31.97.46.227:3478"}])

    def test_sender_url_is_short_lived_and_uses_the_turn_credentials(self):
        uri = windows_turn.sender_url(SESSION, now=1_800_000_000)
        username = "1800000600:" + str(SESSION)
        expected = b64encode(hmac.new(SECRET, username.encode("ascii"), sha1).digest()).decode()
        self.assertEqual(
            uri,
            "turn://1800000600%3A11111111-2222-3333-4444-555555555555:"
            + expected.replace("+", "%2B").replace("/", "%2F").replace("=", "%3D")
            + "@31.97.46.227:27050",
        )
