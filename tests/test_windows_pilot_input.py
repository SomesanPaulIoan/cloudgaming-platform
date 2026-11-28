from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from windows_pilot_input import submit
from windows_pilot_signaling import SignalingConflict


class PilotInputTests(TestCase):
    def test_blocks_system_shortcuts_and_excessive_movement(self):
        conn = Mock()
        packet = {"seq": 1, "keys": [87], "buttons": 0, "dx": 0, "dy": 0}
        for bad in ({"keys": [91]}, {"keys": [18]}, {"keys": [17]}, {"dx": 2401},
                    {"buttons": 4}, {"seq": True}):
            with self.assertRaises(ValueError):
                submit(conn, 1, uuid4(), 1, {**packet, **bad})
        conn.execute.assert_not_called()

    def test_inactive_generation_never_writes_input(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = {"generation": 2, "answer": "sdp"}
        with self.assertRaises(SignalingConflict):
            submit(conn, 1, uuid4(), 1, {"seq": 1, "keys": [87], "buttons": 1, "dx": 2, "dy": -3})
        self.assertEqual(conn.execute.call_count, 1)

    def test_gateway_time_counts_toward_expiry(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = {"generation": 1, "answer": "sdp"}
        packet = {"seq": 1, "keys": [87], "buttons": 0, "dx": 1, "dy": 0}
        with patch("windows_pilot_input.monotonic", return_value=10.5):
            submit(conn, 1, uuid4(), 1, packet, arrived_at=10.0)
            self.assertEqual(conn.execute.call_count, 1)
            submit(conn, 1, uuid4(), 1, packet, arrived_at=10.4)
        self.assertEqual(conn.execute.call_count, 3)
        self.assertAlmostEqual(conn.execute.call_args.args[1][3], 100)
