from contextlib import nullcontext
from pathlib import Path
from runpy import run_path
from unittest import TestCase
from unittest.mock import Mock, patch

from windows_pilot_signaling import SignalingConflict
from windows_sender import run_golden

benchmark = run_path(str(Path(__file__).resolve().parents[1] / "scripts/check-windows-golden.py"))


class GoldenCatalogLaunchTests(TestCase):
    def test_waits_for_steam_before_dispatching_gta(self):
        sender = Mock()
        sender.steam_authenticated.side_effect = [False, True]
        sender.observe.return_value = None
        launch = Mock()
        with patch("windows_sender.WindowsMediaExchange"), patch("windows_sender.sleep"), \
                patch("windows_sender.monotonic", side_effect=range(30)):
            self.assertFalse(run_golden(
                sender, Mock(), Mock(), 1, lambda: launch.called, launch_game=launch,
            ))
        self.assertEqual(sender.steam_authenticated.call_count, 2)
        launch.assert_called_once_with()


    def test_retries_a_dispatched_launch_when_no_window_appears(self):
        sender = Mock()
        sender.steam_authenticated.return_value = True
        sender.observe.return_value = None
        sender.launch_authenticated_game.return_value = "GTA_LAUNCH_DISPATCHED"
        launch = Mock()
        with patch("windows_sender.WindowsMediaExchange"), patch("windows_sender.sleep"), \
                patch("windows_sender.monotonic", side_effect=range(300)):
            self.assertFalse(run_golden(
                sender, Mock(), Mock(), 1, lambda: sender.launch_authenticated_game.call_count == 2,
                launch_game=launch,
            ))
        launch.assert_called_once_with()
        self.assertEqual(sender.launch_authenticated_game.call_count, 2)

    def test_uses_the_verified_executable_after_two_steam_handoffs(self):
        sender = Mock()
        sender.app_id = 3240220
        sender.steam_authenticated.return_value = True
        sender.observe.return_value = None
        sender.launch_authenticated_game.return_value = "ALREADY_LAUNCHING"
        sender.launch_gta_executable.return_value = "GTA_EXECUTABLE_DISPATCHED"
        launch = Mock()
        with patch("windows_sender.WindowsMediaExchange"), patch("windows_sender.sleep"), \
                patch("windows_sender.monotonic", side_effect=range(300)):
            self.assertFalse(run_golden(
                sender, Mock(), Mock(), 1,
                lambda: sender.launch_gta_executable.called,
                launch_game=launch,
            ))
        launch.assert_called_once_with()
        self.assertEqual(sender.launch_authenticated_game.call_count, 2)
        sender.launch_gta_executable.assert_called_once_with()

    def test_direct_gta_fallback_defers_to_pending_steam_eula(self):
        sender = Mock()
        sender.app_id = 3240220
        sender.steam_authenticated.return_value = True
        sender.observe.return_value = None
        sender.launch_authenticated_game.return_value = "ALREADY_LAUNCHING"
        sender.launch_gta_executable.return_value = "WAITING_FOR_EULA"
        with patch("windows_sender.WindowsMediaExchange"), patch("windows_sender.sleep"), \
                patch("windows_sender.monotonic", side_effect=range(300)):
            self.assertFalse(run_golden(
                sender, Mock(), Mock(), 1, lambda: sender.launch_gta_executable.called,
                launch_game=Mock(),
            ))
        sender.launch_gta_executable.assert_called_once_with()


    def test_retries_one_window_observer_timeout(self):
        sender = Mock()
        sender.observe.side_effect = [TimeoutError("guest busy"), None]
        with patch("windows_sender.WindowsMediaExchange"), patch("windows_sender.sleep"), \
                patch("windows_sender.monotonic", side_effect=range(30)), \
                patch("windows_sender.LOG") as log:
            self.assertFalse(run_golden(
                sender, Mock(), Mock(), 1, lambda: sender.observe.call_count == 2,
            ))
        self.assertEqual(sender.observe.call_count, 2)
        log.warning.assert_called_once()


    def test_retries_game_still_running_when_capture_exits_before_offer(self):
        sender = Mock()
        sender.observe.return_value = "game"
        sender.alive.return_value = False
        sender.game_running.return_value = True
        network = Mock()
        network.signal.side_effect = lambda _: nullcontext(Mock())
        with patch("windows_sender.WindowsMediaExchange") as exchange, patch("windows_sender.sleep"), \
                patch("windows_sender.LOG"):
            exchange.return_value.request.return_value = {"generation": 2, "offer": None}
            self.assertFalse(run_golden(
                sender, network, Mock(), 1, lambda: sender.start.call_count == 2,
            ))
        self.assertEqual(sender.start.call_count, 2)

    def test_confirmed_game_frame_survives_an_immediate_browser_stop(self):
        from contextlib import contextmanager
        from types import SimpleNamespace

        ended = False

        @contextmanager
        def signal(exchange):
            exchange.media_permitted.set()
            yield SimpleNamespace(endpoint="qa", media_connected=lambda: True)

        def control(operation, generation, **_):
            nonlocal ended
            if operation == "select-phase":
                return {"generation": generation + 1}
            if operation == "poll":
                if ended:
                    raise SignalingConflict("Windows media has been closed")
                return {"observed_frame": True}
            if operation == "ready":
                ended = True
            return {}

        sender = Mock()
        sender.observe.return_value = "game"
        sender.alive.return_value = True
        sender.stop.return_value = True
        network = Mock()
        network.signal.side_effect = signal
        with patch("windows_sender.sleep"):
            self.assertTrue(run_golden(sender, network, control, 1, lambda: False))
        sender.stop.assert_called()


class GoldenBenchmarkTests(TestCase):
    def setUp(self):
        self.series = [
            {"atMs": i * 5000, "decoded": i * 300, "presented": i * 280, "freezes": 0}
            for i in range(121)
        ]

    def test_stability_requires_all_ten_minutes(self):
        self.assertEqual(benchmark["stability"](self.series)["decoded_fps"], 60)
        with self.assertRaisesRegex(ValueError, "120 gameplay windows"):
            benchmark["stability"](self.series[:-1])

    def test_stability_rejects_a_frozen_sampling_window(self):
        self.series[50]["decoded"] = self.series[49]["decoded"]
        with self.assertRaisesRegex(ValueError, "Stalled or reset"):
            benchmark["stability"](self.series)

    def test_latency_rejects_insufficient_exact_matches(self):
        report = {"reaction_correlation": {"matched_local_frames": 24, "matched_presentations": 7},
                  "first_presented_reaction_latency": {"samples": 24, "p50_ms": 96, "p95_ms": 105}}
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            benchmark["latency_summary"](report)
