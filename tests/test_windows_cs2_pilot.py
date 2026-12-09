import os
import base64
from ipaddress import IPv4Network
from unittest import TestCase
from unittest.mock import Mock, patch

from staging_topology import RIG_SLOTS, WEBRTC_UDP_PORT_RANGES
from windows_customer_stream import cs2_build, persistent_account, private_slots
from windows_sender import WindowsSender, cs2_media_profile


class WindowsCS2PilotTests(TestCase):
    def test_sender_cleanup_retries_a_busy_qga_and_is_idempotent(self):
        from pathlib import Path
        from types import SimpleNamespace

        runtime = SimpleNamespace(sockets=Path("/unused"), windows_sender_process=(7, 11))
        sender = WindowsSender(runtime, "pcg-client", IPv4Network("172.31.22.0/30"))
        with patch.object(
                sender, "process_check",
                side_effect=[TimeoutError("guest agent busy"), False]) as check, \
                patch("windows_sender.sleep"):
            self.assertTrue(sender.stop())
        self.assertEqual(check.call_count, 2)
        self.assertEqual(check.call_args.kwargs, {"timeout": 45, "boot_timeout": 30})
        self.assertIsNone(runtime.windows_sender_process)
        self.assertTrue(sender.stop())
        self.assertEqual(check.call_count, 2)

    def test_sender_cleanup_retries_an_empty_guest_receipt(self):
        from pathlib import Path
        from types import SimpleNamespace

        runtime = SimpleNamespace(sockets=Path("/unused"), windows_sender_process=(7, 11))
        sender = WindowsSender(runtime, "pcg-client", IPv4Network("172.31.22.0/30"))
        with patch.object(
                sender, "process_check",
                side_effect=[
                    RuntimeError("Windows sender process verification failed: "
                                 "INVALID_RECEIPT: "),
                    False,
                ]) as check, patch("windows_sender.sleep"):
            self.assertTrue(sender.stop())
        self.assertEqual(check.call_count, 2)
        self.assertIsNone(runtime.windows_sender_process)

    def test_webrtc_media_uses_the_rig_transport_port_ranges(self):
        self.assertEqual(WEBRTC_UDP_PORT_RANGES, {
            "rig1": (50000, 50999),
            "rig2": (51000, 51999),
            "rig3": (52000, 52999),
            "rig4": (53000, 53999),
        })
        with self.assertRaisesRegex(ValueError, "port range"):
            WindowsSender(None, "pcg-client", IPv4Network("172.31.22.0/30"),
                          ice_port_range=(51999, 51000))

    def test_warm_gta_uses_the_portable_profile_home(self):
        from windows_interactive import WindowsInteractiveSeat

        seat = WindowsInteractiveSeat(
            "pcg-client", lambda *_: True, home=r"P:\Profile\Windows",
        )

        self.assertEqual(
            seat.profiles("session", "token"),
            r"P:\Profile\Windows\Documents\Rockstar Games\GTAV Enhanced\Profiles",
        )

    def test_gta_media_profile_requires_a_supported_resolution(self):
        from windows_sender import gta_media_profile

        with patch.dict(os.environ, {
            "PCG_GTA_VIDEO_KBPS": "25000",
            "PCG_GTA_WIDTH": "2560",
            "PCG_GTA_HEIGHT": "1440",
        }):
            profile = gta_media_profile()
        self.assertEqual((profile["PCG_CS2_WIDTH"], profile["PCG_CS2_HEIGHT"]), (2560, 1440))
        self.assertEqual(profile["PCG_CS2_VIDEO_KBPS"], 25000)
        with patch.dict(os.environ, {
            "PCG_GTA_WIDTH": "2560",
            "PCG_GTA_HEIGHT": "1080",
        }):
            with self.assertRaisesRegex(ValueError, "resolution"):
                gta_media_profile()

    def test_gta_window_placement_accepts_only_qualified_native_outputs(self):
        from pathlib import Path

        placement = Path("guest/windows/Place-QAGtaWindow.ps1").read_text()
        launch = Path("guest/windows/Start-QAGame.ps1").read_text()
        for script in (placement, launch):
            self.assertIn("2560", script)
            self.assertIn("1440", script)
            self.assertNotIn("Expected one active 1080p", script)

    def test_customer_sender_writes_diagnostics_without_admin_acl(self):
        from pathlib import Path

        sender = Path("guest/windows/Test-QAWebRtc.ps1").read_text()
        self.assertIn("Temp\\CloudGaming", sender)
        self.assertNotIn("CloudGamingV2\\webrtc-probe.stderr", sender)

    def test_gta_accepts_steam_cef_eula_windows_with_no_title(self):
        from pathlib import Path

        source = Path("guest/windows/Get-CustomerStreamWindow.ps1").read_text()
        self.assertIn("[string]::IsNullOrWhiteSpace($title)", source)
        self.assertIn(
            "(($agreement -or $login) -and [QAPilotInput]::WindowVisible",
            source,
        )
        self.assertIn("if ([string]::IsNullOrWhiteSpace($Title)", source)
        self.assertIn("function Test-CustomerSteamLoginWindow", source)

    def test_persistent_display_is_reused_only_in_the_verified_mode(self):
        from pathlib import Path

        source = Path("windows_display.py").read_text()
        self.assertIn("DISPLAY_ALREADY_READY", source)
        self.assertIn("$_.CurrentHorizontalResolution -eq 1920", source)
        self.assertIn("if ($currentMonitor)", source)
        self.assertIn("Start-ScheduledTask -InputObject $previous", source)

    def test_warm_gta_brings_the_persistently_offline_game_disk_online(self):
        from pathlib import Path
        from types import SimpleNamespace

        runtime = SimpleNamespace(sockets=Path("/unused"))
        sender = WindowsSender(runtime, "pcg-client", IPv4Network("172.31.22.0/30"))
        with patch.object(sender, "invoke",
                          return_value="WINDOWS_LIBRARY_READY") as invoke:
            self.assertTrue(sender.mount_library("25971420"))

        command = invoke.call_args.args[0]
        self.assertEqual(invoke.call_args.kwargs, {"command_timeout": 130})
        self.assertIn("Set-Disk -Number $disk.Number -IsOffline $false", command)
        self.assertIn("StartsWith('pcg-games')", command)
        self.assertIn("Get-Volume -Partition $partition[0]", command)
        self.assertIn("[pscustomobject]@{}", command)
        self.assertIn("steamwebhelper.exe", command)
        self.assertIn("Update-HostStorageCache", command)

    def test_launch_receipt_writes_a_real_newline_after_ok(self):
        from windows_interactive import launch_receipt

        send = Mock(side_effect=[{"pid": 7}, {"exited": True, "exitcode": 0}])
        with patch("windows_interactive.powershell",
                   return_value='OK\n{"outcome":"MINER_PROCESS_OBSERVED"}'), \
                patch("windows_interactive.monotonic", side_effect=[0, 1]), \
                patch("windows_interactive.sleep"):
            result = launch_receipt(send, "'receipt'", timeout=10)

        self.assertEqual(result, '{"outcome":"MINER_PROCESS_OBSERVED"}')
        wrapper = send.call_args_list[0].args[1]["arg"][-1]
        self.assertIn('"OK`n"', wrapper)
        self.assertNotIn("'OK`n'", wrapper)

    def test_deferred_launch_receipt_does_not_wait_for_a_live_sender(self):
        from windows_interactive import launch_receipt

        send = Mock(side_effect=[
            {"pid": 7},
            {"handle": 9},
            {"count": 5, "buf-b64": base64.b64encode(b"OK\n42:99").decode()},
            {},
        ])
        with patch("windows_interactive.monotonic", side_effect=[0, 1]):
            result = launch_receipt(
                send, "'receipt'", timeout=10, defer_read=True,
                capture_output=True,
            )
        self.assertTrue(str(result).endswith(".receipt"))
        self.assertFalse(any(
            call.args[0] == "guest-exec-status"
            for call in send.call_args_list if call.args
        ))

    def test_cs2_quality_profile_is_bounded_and_defaults_to_baseline(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(cs2_media_profile(), {
                "PCG_CS2_VIDEO_KBPS": 5000,
                "PCG_CS2_VIDEO_FEC_PERCENT": 10,
                "PCG_CS2_AUDIO_KBPS": 64,
                "PCG_CS2_AUDIO_FRAME_MS": 20,
                "PCG_CS2_PLAYOUT_MAX_MS": 0,
                "PCG_CS2_SEPARATE_AUDIO_SYNC": 0,
                "PCG_CS2_WIDTH": 1920,
                "PCG_CS2_HEIGHT": 1080,
            })
        with patch.dict(os.environ, {
            "PCG_CS2_VIDEO_KBPS": "15000",
            "PCG_CS2_VIDEO_FEC_PERCENT": "10",
            "PCG_CS2_AUDIO_KBPS": "128",
            "PCG_CS2_AUDIO_FRAME_MS": "10",
            "PCG_CS2_PLAYOUT_MAX_MS": "20",
            "PCG_CS2_SEPARATE_AUDIO_SYNC": "1",
            "PCG_CS2_WIDTH": "2560",
            "PCG_CS2_HEIGHT": "1440",
        }, clear=True):
            profile = cs2_media_profile()
            self.assertEqual(profile["PCG_CS2_VIDEO_KBPS"], 15000)
            self.assertEqual(profile["PCG_CS2_AUDIO_KBPS"], 128)
            self.assertEqual(profile["PCG_CS2_AUDIO_FRAME_MS"], 10)
            self.assertEqual(profile["PCG_CS2_PLAYOUT_MAX_MS"], 20)
            self.assertEqual(profile["PCG_CS2_SEPARATE_AUDIO_SYNC"], 1)
            self.assertEqual(profile["PCG_CS2_WIDTH"], 2560)
        with patch.dict(os.environ, {"PCG_CS2_VIDEO_KBPS": "9999"}, clear=True):
            with self.assertRaisesRegex(ValueError, "PCG_CS2_VIDEO_KBPS"):
                cs2_media_profile()

    def test_worker_survives_a_controller_gateway_restart(self):
        from threading import Event
        from unittest.mock import Mock

        from windows_catalog_worker import WindowsCatalogWorker

        stop = Event()
        worker = object.__new__(WindowsCatalogWorker)
        worker.run_pending = Mock(side_effect=[OSError("HTTP Error 502"), False])

        waits = 0

        def stop_after_retry(_seconds):
            nonlocal waits
            waits += 1
            if waits >= 2:
                stop.set()

        with patch.object(stop, "wait", side_effect=stop_after_retry):
            worker.serve(stop, wait_seconds=0)
        self.assertEqual(worker.run_pending.call_count, 2)

    def test_silent_cs2_retry_uses_the_steam_launch_uri_once(self):
        from itertools import count
        from types import SimpleNamespace
        from unittest.mock import Mock, call
        from uuid import uuid4

        from windows_sender import run_golden

        sender = Mock(app_id=730)
        sender.observe.return_value = None
        sender.launch_authenticated_game.return_value = "CS2_LAUNCH_DISPATCHED"
        sender.cs2_launch_diagnostics.return_value = (
            "registered=True steam_state=4 cs2_processes=0 steam_events=0 flags= steam_connection=unknown"
        )
        network = SimpleNamespace(
            permit_media_endpoints=Mock(),
            permit_media_addresses=Mock(),
            session=uuid4(),
        )
        with patch("windows_sender.sleep"), patch("windows_sender.monotonic", side_effect=count(0, 9)):
            self.assertFalse(run_golden(sender, network, Mock(), 1,
                                       lambda: sender.launch_authenticated_game.call_count == 2,
                                       launch_game=Mock()))
        self.assertEqual(sender.launch_authenticated_game.call_args_list, [call(), call(use_cs2_uri=True)])

    def test_game_first_frame_does_not_depend_on_the_guest_agent_probe(self):
        from contextlib import contextmanager
        from types import SimpleNamespace
        from unittest.mock import Mock
        from uuid import uuid4

        from windows_sender import run_golden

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
                return {"observed_frame": True}
            if operation == "ready":
                ended = True
            return {}

        sender = Mock(app_id=730)
        sender.observe.return_value = "game"
        sender.alive.side_effect = TimeoutError("busy guest agent")
        network = SimpleNamespace(
            permit_media_endpoints=Mock(),
            permit_media_addresses=Mock(),
            signal=signal,
            session=uuid4(),
        )
        with patch("windows_sender.sleep"):
            self.assertTrue(run_golden(sender, network, control, 1, lambda: ended))
        sender.alive.assert_not_called()

    def test_capture_receipt_recovery_reads_the_same_file_after_timeout(self):
        from base64 import b64encode
        from contextlib import contextmanager
        from pathlib import PureWindowsPath
        from unittest.mock import Mock

        from windows_interactive import read_launch_receipt

        receipt = PureWindowsPath(r"C:\protected\capture.receipt")
        raw = b"1234:134500000000000000"
        timed_out = Mock(side_effect=TimeoutError)
        recovered = Mock(side_effect=[7, {"count": len(raw), "buf-b64": b64encode(raw).decode()}, {}])
        channels = iter((timed_out, recovered))

        @contextmanager
        def reconnect():
            yield next(channels)

        with patch("windows_interactive.sleep"):
            self.assertEqual(read_launch_receipt(reconnect, receipt), raw.decode())
        arguments = ("guest-file-open", {"path": str(receipt), "mode": "rb"})
        timed_out.assert_called_once_with(*arguments)
        self.assertEqual(recovered.call_args_list[0].args, arguments)

    def test_write_permissions_are_only_requested_for_the_disposable_library(self):
        from contextlib import nullcontext
        from ipaddress import IPv4Network
        from pathlib import Path
        from types import SimpleNamespace

        from windows_sender import WindowsSender

        for readonly in (True, False):
            with self.subTest(readonly=readonly):
                runtime = SimpleNamespace(sockets=Path("/unused"), game_readonly=readonly)
                sender = WindowsSender(runtime, "pcg-client", IPv4Network("172.31.22.0/30"), app_id=730)
                with patch("windows_sender.ready_agent", return_value=nullcontext(None)), \
                        patch("windows_sender.powershell", return_value="MISSING"), \
                        patch("windows_sender.WindowsSaveQga._write") as upload, \
                        patch.object(sender, "_ensure_redistributables") as redistribute, \
                        patch.object(sender, "invoke", return_value="CS2_LIBRARY_READY") as invoke:
                    self.assertTrue(sender.mount_library("27045800", executable_sha256="a" * 64))
                    self.assertEqual("-OverlaySeat 'pcg-client'" in invoke.call_args.args[0], not readonly)
                    redistribute.assert_called_once_with()
                    files = {call.args[1].name: call.args[2] for call in upload.call_args_list}
                    self.assertIn(b'"buildid"', files["cs2-27045800.acf"])
                    self.assertNotIn(b'"LastOwner"', files["cs2-27045800.acf"])
                    self.assertIn("Prepare-SteamCommonRedist.ps1", files)

    def test_cs2_prerequisites_are_installed_before_steam_can_request_elevation(self):
        from pathlib import Path

        setup = Path("guest/windows/Prepare-SteamCommonRedist.ps1").read_text()
        library = Path("guest/windows/Prepare-CS2Library.ps1").read_text()

        self.assertIn("VC_redist.x86.exe", setup)
        self.assertIn("VC_redist.x64.exe", setup)
        self.assertIn("DXSETUP.exe", setup)
        self.assertIn("@('/install', '/quiet', '/norestart')", setup)
        self.assertIn("@('/silent')", setup)
        self.assertIn("Microsoft Corporation", setup)
        self.assertIn("CommonRedist\\vcredist\\2010", setup)
        self.assertIn("CommonRedist\\vcredist\\2022", setup)
        self.assertIn("vcredist_x86.exe", setup)
        self.assertIn("vcredist_x64.exe", setup)
        self.assertIn("14.51.36247.0", setup)
        self.assertIn("CommonRedist\\DirectX\\Jun2010", setup)
        self.assertIn("libraryfolders.vdf", setup)
        self.assertIn("directx_Jun2010_redist.exe", setup)
        self.assertIn("'/Q'", setup)
        self.assertIn("RegistryView]::Registry64", setup)
        self.assertIn("RegistryView]::Registry32", setup)
        self.assertIn("STEAM_COMMON_REDIST_READY", setup)
        prerequisite_call = library.index("Prepare-SteamCommonRedist.ps1")
        stop_return = library.index("'CS2_STEAM_STOPPED'")
        self.assertLess(prerequisite_call, stop_return)

    def test_cs2_process_probe_distinguishes_absence_from_unverified_console(self):
        from ipaddress import IPv4Network

        from windows_sender import WindowsSender

        sender = WindowsSender(None, "pcg-client", IPv4Network("172.31.22.0/30"), app_id=730)
        with patch.object(sender, "invoke", side_effect=("NOT_RUNNING", "RUNNING", "CONSOLE_UNVERIFIED")) as invoke:
            self.assertFalse(sender.game_running())
            command = invoke.call_args.args[0]
            self.assertIn("Get-CimInstance Win32_Process", command)
            self.assertTrue(sender.game_running())
            with self.assertRaisesRegex(RuntimeError, "interactive Windows seat"):
                sender.game_running()

    def test_cs2_uploads_owner_checks_even_with_an_older_golden(self):
        from contextlib import nullcontext
        from ipaddress import IPv4Network
        from pathlib import Path
        from types import SimpleNamespace

        from windows_sender import WindowsSender

        sender = WindowsSender(SimpleNamespace(sockets=Path("/unused")), "pcg-client",
                               IPv4Network("172.31.22.0/30"), app_id=730)
        with patch("windows_sender.ready_agent", return_value=nullcontext(None)), \
                patch("windows_sender.powershell"), patch("windows_sender.WindowsSaveQga._write") as upload:
            sender.install_capture_scripts()
        files = {call.args[1].name: call.args[2] for call in upload.call_args_list}
        self.assertIn(b"OwnerSid(int pid)", files["Get-QAGameImage.ps1"])
        self.assertIn(b"IsOwnedBy(string seatSid)", files["CustomerConsole.cs"])

    def test_all_configured_rig2_slots_are_available_to_every_approved_account(self):
        rig = "rig2"
        gta, c1, cs2 = (RIG_SLOTS[rig][bdf].uuid for bdf in
                        ("0000:01:00.0", "0000:c1:00.0", "0000:c2:00.0"))
        with patch.dict(os.environ, {
            "PCG_WINDOWS_CUSTOMER_STREAM": "1",
            # A stale deployment allowlist must not narrow commercial access.
            "PCG_WINDOWS_CUSTOMER_ACCOUNTS": "1,157",
            "PCG_WINDOWS_CS2_ACCOUNTS": "1,157",
            "PCG_WINDOWS_CUSTOMER_RIG": rig,
            "PCG_WINDOWS_CUSTOMER_GPUS": f"{gta},{c1},{cs2}",
        }, clear=True):
            self.assertEqual(private_slots(200, 730), ())
            self.assertEqual(private_slots(200, 3240220),
                             ((rig, gta), (rig, c1), (rig, cs2)))
            with patch.dict(os.environ, PCG_WINDOWS_CS2_BUILD="27045800"):
                self.assertEqual(cs2_build(), "27045800")
                self.assertEqual(private_slots(200, 730),
                                 ((rig, gta), (rig, c1), (rig, cs2)))
                self.assertEqual(private_slots(201, 730),
                                 ((rig, gta), (rig, c1), (rig, cs2)))
                with patch.dict(os.environ, PCG_WINDOWS_CUSTOMER_GPUS=gta):
                    self.assertEqual(private_slots(200, 730), ((rig, gta),))
            with patch.dict(os.environ, PCG_WINDOWS_CS2_BUILD="27045800?"):
                self.assertEqual(private_slots(200, 730), ())

    def test_all_19_gpus_are_available_across_the_four_rigs(self):
        configured = {
            rig: ",".join(slot.uuid for slot in RIG_SLOTS[rig].values())
            for rig in ("rig1", "rig2", "rig3", "rig4")
        }
        environment = {
            "PCG_WINDOWS_CUSTOMER_STREAM": "1",
            "PCG_WINDOWS_CUSTOMER_ACCOUNTS": "1,157",
            "PCG_WINDOWS_CS2_ACCOUNTS": "1,157",
            "PCG_WINDOWS_CUSTOMER_RIGS": "rig1,rig2,rig3,rig4",
            "PCG_WINDOWS_CS2_BUILD": "27045800",
            **{f"PCG_WINDOWS_CUSTOMER_GPUS_{rig.upper()}": gpus
               for rig, gpus in configured.items()},
        }
        expected = tuple((rig, slot.uuid) for rig in ("rig1", "rig2", "rig3", "rig4")
                         for slot in RIG_SLOTS[rig].values())
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(len(private_slots(200, 3240220)), 19)
            self.assertEqual(private_slots(200, 3240220), expected)
            self.assertEqual(private_slots(200, 730), expected)
            self.assertEqual(private_slots(201, 730), expected)
            with patch.dict(os.environ, PCG_WINDOWS_PERSISTENT_ACCOUNTS="201"):
                self.assertFalse(persistent_account(200))
                self.assertTrue(persistent_account(201))

    def test_windows_leases_on_all_rig2_catalog_slots_are_maintenance_exempt(self):
        from pathlib import Path
        from uuid import uuid4

        import psycopg

        dsn = os.environ.get("TEST_DATABASE_URL")
        if not dsn:
            self.skipTest("requires isolated PostgreSQL")
        with psycopg.connect(dsn) as conn, conn.transaction(force_rollback=True):
            conn.execute("CREATE TABLE sessions (id uuid, rig text, gpu text, state text, game_app_id integer)")
            conn.execute("CREATE TABLE windows_customer_streams (session_id uuid)")
            conn.execute("CREATE TABLE browser_rigs (rig text, gpu text, maintenance_owner text, windows_catalog boolean)")
            slots = ("0000:01:00.0", "0000:81:00.0", "0000:82:00.0",
                     "0000:c1:00.0", "0000:c2:00.0")
            for bdf in slots:
                conn.execute("INSERT INTO browser_rigs VALUES ('rig2', %s, 'fixture', true)",
                             (RIG_SLOTS["rig2"][bdf].uuid,))
            sql = Path("migrations/windows-cs2-all-rig2-slots.sql").read_text()
            conn.execute(sql.removeprefix("BEGIN;").removesuffix("COMMIT;\n"))
            conn.execute("CREATE TRIGGER fixture BEFORE INSERT ON sessions "
                         "FOR EACH ROW EXECUTE FUNCTION guard_gpu_maintenance()")

            for bdf, app_id, windows_lease, allowed in (
                ("0000:c2:00.0", 730, True, True),
                ("0000:c2:00.0", 730, False, False),
                ("0000:01:00.0", 730, True, True),
                ("0000:81:00.0", 730, True, True),
                ("0000:82:00.0", 730, True, True),
                ("0000:c1:00.0", 730, True, True),
                ("0000:01:00.0", 730, False, False),
                ("0000:01:00.0", 3240220, True, True),
            ):
                with self.subTest(bdf=bdf, app_id=app_id, windows_lease=windows_lease):
                    lease_id = uuid4()
                    gpu = RIG_SLOTS["rig2"][bdf].uuid
                    if windows_lease:
                        conn.execute("INSERT INTO windows_customer_streams VALUES (%s)", (lease_id,))
                    with conn.transaction():
                        query = "INSERT INTO sessions VALUES (%s, 'rig2', %s, 'REQUESTED', %s)"
                        if allowed:
                            conn.execute(query, (lease_id, gpu, app_id))
                        else:
                            with self.assertRaises(psycopg.errors.ExclusionViolation), conn.transaction():
                                conn.execute(query, (lease_id, gpu, app_id))
