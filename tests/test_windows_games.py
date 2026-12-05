from contextlib import nullcontext
from ipaddress import IPv4Network
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from windows_games import CATALOG_APP_IDS, GAMES, game
from windows_sender import WindowsSender


class WindowsGameCatalogTests(TestCase):
    def test_new_catalog_games_have_reviewed_launch_identity(self):
        self.assertEqual(
            CATALOG_APP_IDS,
            {730, 271590, 3240220, 1174180, 990080, 1091500},
        )
        self.assertEqual(game(271590).executable_path.name, "GTA5.exe")
        self.assertEqual(game(1174180).executable_path.name, "RDR2.exe")
        self.assertEqual(game(990080).executable_path.name, "HogwartsLegacy.exe")
        self.assertEqual(game(1091500).executable_path.name, "Cyberpunk2077.exe")
        self.assertEqual(GAMES[1091500].executable_path.parent.name, "x64")

    def test_standard_game_launch_dispatches_its_steam_app_id(self):
        sender = WindowsSender(
            SimpleNamespace(sockets=Path("/unused")),
            "pcg-client",
            IPv4Network("172.31.22.0/30"),
            app_id=1174180,
        )
        with patch.object(sender, "steam_authenticated", return_value=True), \
                patch.object(sender, "game_running", return_value=False), \
                patch("windows_sender.ready_agent", return_value=nullcontext(Mock())), \
                patch("windows_sender.launch_receipt",
                      return_value="STEAM_LAUNCH_DISPATCHED") as launch:
            self.assertEqual(
                sender.launch_authenticated_game(),
                "STEAM_LAUNCH_DISPATCHED",
            )
        self.assertIn("-applaunch 1174180", launch.call_args.args[1])

    def test_standard_library_mount_verifies_the_configured_executable_digest(self):
        sender = WindowsSender(
            SimpleNamespace(sockets=Path("/unused")),
            "pcg-client",
            IPv4Network("172.31.22.0/30"),
            app_id=271590,
        )
        sender.invoke = Mock(return_value="CATALOG_LIBRARY_READY")

        self.assertTrue(sender.mount_standard_library("24129523", "a" * 64))
        self.assertIn(
            "$gameHash -ne '" + "A" * 64 + "'",
            sender.invoke.call_args.args[0],
        )
        self.assertIn(
            "[IO.File]::Move($pending, $pins)",
            sender.invoke.call_args.args[0],
        )
