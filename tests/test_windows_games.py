from contextlib import nullcontext
import hashlib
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
            {570, 730, 271590, 3240220, 1174180, 990080, 1091500,
             230410, 2357570, 236390, 578080},
        )
        self.assertEqual(game(271590).executable_path.name, "GTA5.exe")
        self.assertEqual(game(1174180).executable_path.name, "RDR2.exe")
        self.assertEqual(game(990080).executable_path.name, "HogwartsLegacy.exe")
        self.assertEqual(game(1091500).executable_path.name, "Cyberpunk2077.exe")
        self.assertEqual(GAMES[1091500].executable_path.parent.name, "x64")
        self.assertEqual(game(570).executable_path.name, "dota2.exe")
        self.assertEqual(game(2357570).executable_path.name, "Overwatch.exe")
        self.assertEqual(game(578080).executable_path.name, "TslGame.exe")
        self.assertEqual(game(236390).executable_path.name, "aces.exe")
        self.assertEqual(game(230410).executable_path.name, "Warframe.x64.exe")
        self.assertEqual(
            {app_id: game(app_id).build for app_id in (570, 2357570, 578080, 236390, 230410)},
            {
                570: "27160998",
                2357570: "26464179",
                578080: "27062004",
                236390: "27137633",
                230410: "25757057",
            },
        )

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

    def test_catalog_sender_passes_turn_without_native_quote_characters(self):
        sender = WindowsSender(
            SimpleNamespace(sockets=Path("/unused")),
            "pcg-client",
            IPv4Network("172.31.22.0/30"),
            app_id=570,
        )
        endpoint = "http://10.0.2.2:18751/" + "a" * 32 + "/whip"
        turn = "turn://user:secret@31.97.46.227:27050"
        with patch("windows_sender.ready_agent", return_value=nullcontext(Mock())), \
                patch("windows_sender.launch_receipt", return_value="123:456") as launch, \
                patch("windows_sender.read_launch_receipt", return_value="123:456"):
            self.assertTrue(sender.start("auth", endpoint, sender_turn=turn))
        command = launch.call_args.args[1]
        self.assertIn("-PilotTurnUrl " + turn, command)

    def test_launch_and_capture_scripts_cover_every_catalog_title(self):
        root = Path(__file__).resolve().parents[1] / "guest" / "windows"
        titles = (
            (1091500, "Cyberpunk2077"),
            (1174180, "RDR2"),
            (990080, "HogwartsLegacy"),
            (271590, "GTA5"),
            (3240220, "GTA5_Enhanced"),
            (730, "cs2"),
            (570, "dota2"),
            (2357570, "Overwatch"),
            (578080, "TslGame"),
            (236390, "aces"),
            (230410, "Warframe.x64"),
        )
        start = (root / "Start-QAGame.ps1").read_text(encoding="utf-8")
        capture = (root / "Test-GameCapture.ps1").read_text(encoding="utf-8")
        stream = (root / "Get-CustomerStreamWindow.ps1").read_text(encoding="utf-8")
        for app_id, process in titles:
            self.assertRegex(start, rf"(?m)^\s*{app_id}\s*=\s*'{process.replace('.', r'\.')}'")
        for _, process in titles:
            self.assertIn(process, capture)
            self.assertIn(process, stream)

    def test_reviewed_game_only_capture_plugin_is_pinned(self):
        plugin = (
            Path(__file__).resolve().parents[1]
            / "guest" / "windows" / "assets" / "gstd3d11.dll"
        )
        self.assertEqual(
            hashlib.sha256(plugin.read_bytes()).hexdigest(),
            "f227db4cb488f0ea473db450aa00a7e445ede110059f884186dd8641e46d9e35",
        )

    def test_virtual_display_connection_survives_the_worker_process(self):
        source = (Path(__file__).resolve().parents[1] / "windows_display.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("ConnectPersistentDisplay.ps1", source)
        self.assertIn("PersistentVirtualDisplay", source)
        self.assertIn("New-ScheduledTaskTrigger -AtStartup", source)
        self.assertIn("-User SYSTEM -RunLevel Highest", source)
        self.assertIn("while ($true)", source)
        self.assertIn("Monitor: connected", source)

    def test_catalog_ice_is_pinned_to_the_slot_router_mapping(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "scripts" / "windows-catalog-worker.py"
        ).read_text(encoding="utf-8")
        self.assertIn("ice_port_range=(slot.media_port, slot.media_port)", source)
        self.assertNotIn("ice_port_range=WEBRTC_UDP_PORT_RANGES[rig]", source)

    def test_standard_library_mount_verifies_the_configured_executable_digest(self):
        sender = WindowsSender(
            SimpleNamespace(sockets=Path("/unused")),
            "pcg-client",
            IPv4Network("172.31.22.0/30"),
            app_id=271590,
        )
        sender._ensure_script_bundle = Mock()
        sender._ensure_redistributables = Mock()
        sender.invoke = Mock(return_value="CATALOG_LIBRARY_READY")

        self.assertTrue(sender.mount_standard_library("24129523", "a" * 64))
        sender._ensure_script_bundle.assert_called_once()
        sender._ensure_redistributables.assert_called_once_with()
        sender_source = (
            Path(__file__).resolve().parents[1] / "windows_sender.py"
        ).read_text(encoding="utf-8")
        self.assertIn("redist-bundle-", sender_source)
        self.assertIn("if current.strip() == \"READY\"", sender_source)
        self.assertIn(
            "$gameHash -ne '" + "A" * 64 + "'",
            sender.invoke.call_args.args[0],
        )
        self.assertIn(
            "Prepare-SteamCommonRedist.ps1",
            sender.invoke.call_args.args[0],
        )
        redist = (
            Path(__file__).resolve().parents[1]
            / "guest" / "windows" / "Prepare-SteamCommonRedist.ps1"
        ).read_text(encoding="utf-8")
        self.assertIn("vcredist\\2013\\vcredist_x86.exe", redist)
        self.assertIn("Add-WindowsCapability -Online -Name 'NetFx3~~~~'", redist)
        self.assertIn("Microsoft-Windows-NetFx3-OnDemand-Package", redist)
        self.assertIn("x86 Update 3 14.0.24215.0 1", redist)
        self.assertIn("x86 14.10.25008.0 1", redist)
        self.assertIn("Jun2010_D3DX9_43_$($architecture.Name).cab", redist)
        self.assertIn("Assert-MicrosoftInstaller $runtime[0].FullName", redist)
        self.assertIn("ConsentPromptBehaviorUser", redist)
        self.assertLess(
            redist.index("steam-common-redist.ready"),
            redist.index("IsSystem"),
        )
        self.assertIn("Prepare-GameFirewall.ps1", sender.invoke.call_args.args[0])
        self.assertIn(
            "[IO.File]::Move($pending, $pins)",
            sender.invoke.call_args.args[0],
        )

    def test_anticheat_services_use_only_game_supplied_signed_installers(self):
        root = Path(__file__).resolve().parents[1] / "guest" / "windows"
        setup = (root / "Prepare-GameAntiCheat.ps1").read_text(encoding="utf-8")
        sender = (Path(__file__).resolve().parents[1] / "windows_sender.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("[ValidateSet(578080, 236390)]", setup)
        self.assertIn("TslGame_BE.exe", setup)
        self.assertIn("aces_BE.exe", setup)
        self.assertIn("BattlEye Innovations", setup)
        self.assertIn("Start-Service -Name 'BEService'", setup)
        self.assertIn("$AppId BattlEye service did not start", setup)
        self.assertIn("StartName -notmatch", setup)
        self.assertIn("Prepare-GameAntiCheat.ps1", sender)
        prelaunch = sender.index(
            "if ('{self.app_id}' -in @('578080', '236390'))"
        )
        dispatch = sender.index(
            "[CustomerConsole]::Run($principal.SID.Value, $steam.FullName, '{arguments}', 0)"
        )
        self.assertLess(prelaunch, dispatch)
        self.assertNotIn("EasyAntiCheat", setup)

    def test_warframe_firewall_setup_uses_the_signed_official_launcher(self):
        root = Path(__file__).resolve().parents[1] / "guest" / "windows"
        setup = (root / "Prepare-GameFirewall.ps1").read_text(encoding="utf-8")
        sender = (Path(__file__).resolve().parents[1] / "windows_sender.py").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "[ValidateSet(1091500, 1174180, 990080, 271590, 3240220, "
            "730, 570, 2357570, 578080, 236390, 230410)]",
            setup,
        )
        self.assertIn("Warframe\\Tools\\Launcher.exe", setup)
        self.assertIn("Digital Extremes", setup)
        self.assertEqual(setup.count("Warframe Steam "), 8)
        self.assertIn("taskkill.exe", setup)
        self.assertIn("Prepare-GameFirewall.ps1", sender)
        stream = (root / "Get-CustomerStreamWindow.ps1").read_text(encoding="utf-8")
        self.assertIn("$AppId -eq 230410", stream)
        self.assertIn("Warframe\\Tools\\Launcher.exe", stream)
        self.assertIn("-NotePropertyName Launcher", sender)

    def test_overwatch_firewall_is_signed_and_port_scoped(self):
        root = Path(__file__).resolve().parents[1]
        setup = (root / "guest" / "windows" / "Prepare-GameFirewall.ps1").read_text(
            encoding="utf-8"
        )
        sender = (root / "windows_sender.py").read_text(encoding="utf-8")
        window = (root / "guest" / "windows" / "Get-CustomerStreamWindow.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("Overwatch\\Overwatch.exe", setup)
        self.assertIn("Blizzard Entertainment", setup)
        self.assertIn("-LocalPort 1119,3724,6113", setup)
        self.assertIn("-LocalPort 3478-3479,5060,5062,6250,12000-64000", setup)
        self.assertIn("Get-NetFirewallRule -Name 'TCP Query User*'", setup)
        self.assertIn("$authentication.Overwatch", window)
        self.assertIn("$authentication.BlizzardBrowser", window)
        self.assertIn(
            "Overwatch\\BlizzardBrowser\\BlizzardBrowser.exe",
            window,
        )
        self.assertIn("-NotePropertyName BlizzardBrowser", sender)
        self.assertIn(
            "The Overwatch official browser did not pass publisher validation.",
            sender,
        )
        self.assertIn("Battle.net", sender)
        self.assertIn(
            "titles=@('Sign in to Steam','Steam Sign In','Steam Login','Steam Guard')",
            sender,
        )
        self.assertNotIn(
            "titles=@('Steam','Sign in to Steam')",
            sender,
        )
        self.assertIn("[QAPilotInput]::TryFocusVerifiedWindow($handle, $process.Id)", window)
        self.assertIn("auth_grace = 600 if sender.app_id in (3240220, 230410, 2357570)", sender)
        self.assertIn(
            "$firewall = & '{SCRIPTS}\\Prepare-GameFirewall.ps1' -AppId {self.app_id}",
            sender,
        )
        input_script = (
            root / "guest" / "windows" / "Run-QAPilotInput.ps1"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "$CustomerPhase -eq 'auth' -and $state.seq -gt $last -and $state.absolute",
            input_script,
        )
        self.assertIn(
            "$CustomerPhase -eq 'auth' -or $CustomerAppId -in @(730, 230410, 2357570)",
            input_script,
        )

    def test_dota_firewall_is_program_scoped_and_signed(self):
        root = Path(__file__).resolve().parents[1]
        setup = (root / "guest" / "windows" / "Prepare-GameFirewall.ps1").read_text(
            encoding="utf-8"
        )
        sender = (root / "windows_sender.py").read_text(encoding="utf-8")
        self.assertIn(
            r"dota 2 beta\game\bin\win64\dota2.exe", setup
        )
        self.assertIn(r"(?:CN|O)=Valve\b", setup)
        for name in (
            "TCP-In", "TCP-Out", "UDP-In", "UDP-Out",
        ):
            self.assertIn(
                f"CloudGaming Dota 2 ({name})", setup
            )
        self.assertIn("-Program $launcher", setup)
        self.assertIn(
            "$firewall = & '{SCRIPTS}\\Prepare-GameFirewall.ps1' -AppId {self.app_id}",
            sender,
        )
        self.assertIn("CloudGaming Pilot Streaming (TCP-In)", setup)
        self.assertIn("CloudGaming Pilot Streaming (UDP-In)", setup)
        self.assertIn("-LocalPort 50000-52999", setup)
        self.assertIn("PickerHost.exe", setup)
        self.assertIn("FirewallNotificationDialogServer", setup)
