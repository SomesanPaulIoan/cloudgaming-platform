"""Check the warm handoff order and its failure fence."""
import json
from contextlib import nullcontext
from ipaddress import IPv4Network
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, call, patch
from uuid import uuid4

from windows_catalog_worker import WindowsCatalogWorker
from windows_pilot_signaling import SignalingConflict
from windows_warm_bootstrap import (
    configure_dwm_frame_rate,
    ensure_idle_account,
    ensure_idle_console,
)
from windows_warm_seat import WindowsHandoffCancelled, WindowsWarmSeat
from windows_warm_guest import WindowsWarmGuest, _CS2CustomerLease, _CustomerLease
from windows_profile_volume import WindowsProfileVolume
from windows_lease_network import WindowsLeaseNetwork
from windows_media_exchange import WindowsMediaExchange
from windows_warm_runtime import WindowsWarmLease, WindowsWarmLibrary
from windows_worker import WindowsGameCloseTimeout


class WarmSeatTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.trace = Mock()
        self.trace.cleanup.return_value = True
        self.trace.share.return_value = True
        self.seat = WindowsWarmSeat(Path(directory.name), Path(directory.name) / "agent.sock",
                                    f"GPU-{uuid4()}", self.trace.verify, self.trace.share)
        self.seat._miner = self.trace.miner
        self.lease = uuid4()
        self.seat.start_idle(uuid4(), 1)
        self.trace.reset_mock()

    def state(self):
        return json.loads(self.seat.state_path.read_text())

    def test_dwm_frame_limit_is_reloaded_before_capture(self):
        runtime = SimpleNamespace(sockets=Path("/run/nonexistent"))
        with patch("windows_warm_bootstrap.ready_agent",
                   return_value=nullcontext(Mock())), \
                patch("windows_warm_bootstrap.powershell",
                      return_value="DWM_FRAME_INTERVAL_60") as invoke:
            configure_dwm_frame_rate(runtime)
        script = invoke.call_args.args[1][-1]
        self.assertIn("Terminal Server\\WinStations", script)
        self.assertIn("SOFTWARE\\Microsoft\\Windows\\Dwm", script)
        self.assertIn("Stop-Process -Force", script)
        self.assertIn("dwm-frame-interval-60.state", script)

    def test_detaches_profile_before_resuming_idle_mining(self):
        with self.seat.checkout(self.lease, self.trace.volume, "pcg-client", self.trace.cleanup,
                                enroll=self.trace.enroll):
            self.trace.game()
        self.assertEqual(self.trace.mock_calls, [
            call.miner("Quiesce", self.lease, 2),
            call.enroll(),
            call.volume.attach(),
            call.volume.activate("pcg-client"),
            call.game(),
            call.cleanup(),
            call.volume.detach(),
        ])
        self.assertEqual(self.state(), {
            "revision": 3, "session": str(self.lease), "phase": "resuming"})
        self.assertFalse(self.seat.idle())
        self.seat._miner_receipt = Mock(
            return_value={"outcome": "MINER_SHARE_ACCEPTED", "revision": 3})
        self.assertFalse(self.seat.reconcile())
        self.assertEqual(self.state()["phase"], "mining")
        self.assertTrue(self.seat.idle())
        self.assertTrue(self.seat.reconcile())
        self.assertEqual(self.state(), {"revision": 3, "phase": "idle"})
        self.assertTrue(self.seat.idle())

    def test_reconcile_restarts_a_stopped_idle_miner_under_a_new_fence(self):
        self.seat._record({"revision": 1, "session": str(self.lease), "phase": "mining"})
        self.seat._miner_receipt = Mock(return_value={
            "outcome": "MINER_STOPPED", "revision": 1,
            "reason": "gpu_initialization",
        })
        self.assertFalse(self.seat.reconcile())
        self.trace.miner.assert_called_once_with("Resume", self.lease, 2)
        self.assertEqual(self.state(), {
            "revision": 2, "session": str(self.lease), "phase": "mining"})
        self.seat._miner_receipt = Mock(return_value={
            "outcome": "MINER_SHARE_ACCEPTED", "revision": 2,
        })
        self.assertTrue(self.seat.reconcile())
        self.assertEqual(self.state(), {"revision": 2, "phase": "idle"})

    def test_profile_replication_runs_only_after_volume_detach(self):
        order = []
        self.trace.volume.detach.side_effect = lambda: order.append("detach")
        with self.seat.checkout(self.lease, self.trace.volume, "pcg-client", self.trace.cleanup,
                                after_detach=lambda: order.append("sync")):
            pass
        self.assertEqual(order, ["detach", "sync"])
        self.assertEqual(self.state()["phase"], "resuming")

    def test_failed_cleanup_fences_out_the_next_lease(self):
        self.trace.cleanup.return_value = False
        with self.assertRaisesRegex(RuntimeError, "has not been cleaned"):
            with self.seat.checkout(self.lease, self.trace.volume, "pcg-client", self.trace.cleanup):
                pass
        self.assertEqual(self.state()["phase"], "cleaning")
        self.trace.volume.detach.assert_not_called()
        self.assertEqual(self.trace.miner.call_args_list, [call("Quiesce", self.lease, 2)])
        with self.assertRaisesRegex(RuntimeError, "not certified idle"):
            with self.seat.checkout(uuid4(), self.trace.volume, "pcg-client", self.trace.cleanup):
                self.fail("An incomplete handoff accepted a new lease")

    def test_pending_pool_share_does_not_remove_game_capacity(self):
        self.trace.share.return_value = False
        with self.seat.checkout(self.lease, self.trace.volume, "pcg-client", self.trace.cleanup):
            pass
        self.seat._miner_receipt = Mock(
            return_value={"outcome": "MINER_SHARE_PENDING", "revision": 3})
        self.assertFalse(self.seat.reconcile())
        self.assertFalse(self.seat.reconcile())
        self.assertEqual(self.state()["phase"], "mining")
        self.assertTrue(self.seat.idle())

    def test_resume_receipt_allows_cold_console_startup(self):
        self.seat.idle_username = "pcg-idle"
        with patch("windows_warm_seat.ready_agent", return_value=nullcontext(Mock())), \
                patch("windows_warm_seat.launch_receipt",
                      return_value='{"revision":2,"outcome":"MINER_PROCESS_OBSERVED"}') as launch:
            receipt = self.seat._miner_receipt("Resume", self.lease, 2)
        self.assertEqual(receipt["outcome"], "MINER_PROCESS_OBSERVED")
        self.assertEqual(launch.call_args.kwargs["timeout"], 240)

    @patch("windows_warm_seat.sleep")
    def test_quiesce_retries_same_fence_once_before_attaching_profile(self, _sleep):
        self.seat._miner = WindowsWarmSeat._miner.__get__(self.seat)
        self.seat._miner_receipt = Mock(side_effect=[
            TimeoutError(), {"outcome": "GPU_QUIESCED"}, {"outcome": "MINER_PROCESS_OBSERVED"},
        ])
        with self.seat.checkout(self.lease, self.trace.volume, "pcg-client", self.trace.cleanup):
            self.trace.volume.attach.assert_called_once()
        self.seat.reconcile()
        self.assertEqual(self.seat._miner_receipt.call_args_list, [
            call("Quiesce", self.lease, 2), call("Quiesce", self.lease, 2), call("Resume", self.lease, 3),
        ])

    @patch("windows_warm_seat.sleep")
    def test_second_quiesce_timeout_keeps_profile_detached(self, _sleep):
        self.seat._miner = WindowsWarmSeat._miner.__get__(self.seat)
        self.seat._miner_receipt = Mock(side_effect=[
            TimeoutError(), TimeoutError(), {"outcome": "MINER_PROCESS_OBSERVED"},
        ])
        with self.assertRaises(WindowsHandoffCancelled):
            with self.seat.checkout(self.lease, self.trace.volume, "pcg-client", self.trace.cleanup):
                self.fail("Checkout passed without a GPU receipt")
        self.trace.volume.attach.assert_not_called()
        self.assertEqual(self.seat._miner_receipt.call_args_list, [
            call("Quiesce", self.lease, 2), call("Quiesce", self.lease, 2), call("Resume", self.lease, 3),
        ])
        self.assertEqual(self.state()["phase"], "idle")

    @patch("windows_warm_seat.sleep")
    @patch("windows_warm_seat.monotonic", side_effect=[0, 0, 0, 190, 190, 230])
    def test_share_can_arrive_after_the_old_startup_deadline(self, _clock, _sleep):
        self.seat._miner_receipt = Mock(side_effect=[
            {"outcome": "MINER_SHARE_PENDING"},
            {"outcome": "MINER_SHARE_PENDING"},
            {"outcome": "MINER_SHARE_ACCEPTED"},
        ])
        self.assertTrue(self.seat._wait_for_share(self.lease, 2))
        self.assertEqual(self.seat._miner_receipt.call_count, 3)


class WarmCatalogHandoffTests(TestCase):
    def test_idle_account_is_enrolled_before_console_recovery(self):
        runtime = SimpleNamespace(sockets=Path("/runtime/sockets"))
        with patch("windows_warm_bootstrap.ready_agent", return_value=nullcontext(Mock())), \
                patch("windows_warm_bootstrap.WindowsSaveQga._write"), \
                patch("windows_warm_bootstrap.powershell",
                      return_value="IDLE_ACCOUNT_READY") as powershell:
            ensure_idle_account(runtime, "pcg-idle")
        command = powershell.call_args.args[1][-1]
        self.assertIn("Set-ItemProperty -LiteralPath $settings -Name AutoAdminLogon -Value '0'",
                      command)
        self.assertIn("Remove-ItemProperty -LiteralPath $settings -Name DefaultPassword",
                      command)

    @patch("windows_warm_bootstrap.sleep")
    def test_idle_console_token_error_arms_one_reboot_and_verifies_recovery(self, _sleep):
        runtime = SimpleNamespace(sockets=Path("/runtime/sockets"))
        send = Mock()
        with patch("windows_warm_bootstrap.ready_agent",
                   side_effect=[nullcontext(send), nullcontext(send)]), \
                patch("windows_warm_bootstrap.WindowsSaveQga._write"), \
                patch("windows_warm_bootstrap.powershell",
                      side_effect=["session-1-token-error-1008",
                                   "IDLE_CONSOLE_REBOOT_ARMED",
                                   "session-1-verified"]):
            ensure_idle_console(runtime, "pcg-idle")
        send.assert_any_call("guest-exec", {
            "path": r"C:\Windows\System32\shutdown.exe",
            "arg": ["/r", "/f", "/t", "0"],
            "capture-output": False,
        })

    def test_non_idle_slot_reconciles_mining_before_accepting_work(self):
        backend = Mock()
        warm = Mock()
        warm.games = {3240220: {}, 730: {}}
        warm.seat.idle.return_value = False
        warm.seat.reconcile.return_value = False
        worker = WindowsCatalogWorker(backend, Mock(), str(uuid4()), Mock(), "pcg-client",
                                      stopping=lambda: False, warm_runtime=warm)
        self.assertFalse(worker.run_pending())
        warm.seat.reconcile.assert_called_once_with()
        backend.request.assert_not_called()

    def test_mining_slot_verifies_share_without_losing_catalog_capacity(self):
        backend = Mock()
        backend.request.return_value = None
        warm = Mock()
        warm.games = {3240220: {}, 730: {}}
        warm.seat.idle.return_value = True
        warm.seat.phase.return_value = "mining"
        warm.seat.reconcile.return_value = False
        worker = WindowsCatalogWorker(backend, Mock(), str(uuid4()), Mock(), "pcg-client",
                                      stopping=lambda: False, warm_runtime=warm)
        self.assertFalse(worker.run_pending())
        warm.seat.reconcile.assert_called_once_with()
        backend.request.assert_called_once()

    def test_safely_cancelled_handoff_releases_the_catalog_session(self):
        backend = Mock()
        warm = Mock()
        warm.seat.checkout.side_effect = WindowsHandoffCancelled
        gpu, session = str(uuid4()), str(uuid4())
        worker = WindowsCatalogWorker(backend, Mock(), gpu, Mock(), "pcg-client",
                                      stopping=lambda: False, warm_runtime=warm)
        self.assertTrue(worker.run_warm_lease({
            "id": session, "generation": 1, "account_id": 1, "setup": False,
        }))
        self.assertEqual(backend.request.call_args_list[:3], [
            call(gpu, "advance", [session, "PREPARING_GPU"]),
            call(gpu, "stop", [session]),
            call(gpu, "state", [session]),
        ])
        self.assertEqual(backend.request.call_args_list[-1],
                         call(gpu, "finalize", [session, "COMPLETED"]))

    def test_dashboard_stop_before_gameplay_settles_completed(self):
        backend = Mock()
        warm = Mock()
        gpu, session = str(uuid4()), str(uuid4())
        lease = Mock()
        lease.volume = Mock()
        lease.username = "pcg-client"
        lease.enroll = Mock()
        lease.prepare.return_value = (Mock(), Mock())
        backend.request.side_effect = lambda _gpu, action, _args: (
            "PREPARING_STREAM" if action == "state" else {})
        warm.seat.checkout.return_value = nullcontext()
        warm.lease.return_value = lease
        worker = WindowsCatalogWorker(backend, Mock(), gpu, Mock(), "pcg-client",
                                      stopping=lambda: False, warm_runtime=warm)
        with patch("windows_catalog_worker.run_golden",
                   side_effect=SignalingConflict("browser closed")):
            self.assertTrue(worker.run_warm_lease({
                "id": session, "generation": 1, "account_id": 1,
                "setup": False, "app_id": 230410,
            }))
        self.assertIn(call(gpu, "finalize", [session, "COMPLETED"]),
                      backend.request.call_args_list)

    def test_profile_push_starts_after_the_session_is_terminal(self):
        gpu, session = str(uuid4()), str(uuid4())
        order = []
        backend = Mock()

        def control(_gpu, action, _args):
            if action == "state":
                return "PREPARING_STREAM"
            order.append(action)
            return {}

        backend.request.side_effect = control
        lease = Mock()
        lease.volume = Mock()
        lease.username = "pcg-client"
        lease.enroll = Mock()
        lease.prepare.return_value = (Mock(), Mock())
        warm = Mock()
        warm.seat.checkout.return_value = nullcontext()
        warm.lease.return_value = lease
        warm.profiles.sync_push.side_effect = lambda _account: order.append("profile-sync")
        worker = WindowsCatalogWorker(backend, Mock(), gpu, Mock(), "pcg-client",
                                      stopping=lambda: False, warm_runtime=warm)
        with patch("windows_catalog_worker.run_golden", return_value=True):
            self.assertTrue(worker.run_warm_lease({
                "id": session, "generation": 1, "account_id": 1,
                "setup": False, "app_id": 570,
            }))
        self.assertEqual(order[-2:], ["finalize", "profile-sync"])


class WarmGameCleanupTests(TestCase):
    def setUp(self):
        self.trace = Mock()
        self.trace.host.egress = IPv4Network("172.31.0.0/30")
        self.lease = _CustomerLease(self.trace.host, uuid4(), 1, "pcg-a1", False)
        self.lease.interactive = self.trace.interactive
        self.lease.sender = self.trace.sender
        self.lease.checkpoint = self.trace.checkpoint
        self.lease.restore_verified = True
        self.lease.launch_attempted = True
        self.trace.sender.stop.return_value = True
        self.trace.sender.invoke.return_value = "CUSTOMER_GUEST_CLOSED"
        self.trace.interactive.stop.side_effect = [WindowsGameCloseTimeout("test"), True]
        self.stop_args = (self.lease.session, self.lease.token, self.trace.host.runtime)

    def test_checkpoints_before_force_and_verifies_saves_after_stop(self):
        self.lease.cleanup()
        self.assertEqual(self.trace.mock_calls[:5], [
            call.sender.stop(),
            call.interactive.stop(*self.stop_args),
            call.checkpoint(active=True),
            call.interactive.stop(*self.stop_args, force_close=True),
            call.checkpoint(),
        ])
        self.assertTrue(self.lease.checkpoint_verified)

    def test_failed_checkpoint_prevents_forced_closure(self):
        self.trace.checkpoint.side_effect = RuntimeError("Vault unavailable")
        with self.assertRaisesRegex(RuntimeError, "Vault unavailable"):
            self.lease.cleanup()
        self.trace.interactive.stop.assert_called_once_with(*self.stop_args)
        self.trace.sender.invoke.assert_not_called()
        self.assertFalse(self.lease.checkpoint_verified)


class WarmMultiGameTests(TestCase):
    def test_media_exchange_authorizes_browser_ip_before_the_answer(self):
        calls = []
        polls = iter((
            {"candidate_ipv4": "188.27.131.250", "answer": None},
            {"candidate_ipv4": "188.27.131.250", "answer": "answer",
             "media_endpoints": [{"ip": "188.27.131.250", "port": 62134}]},
        ))
        exchange = WindowsMediaExchange(
            lambda operation, **_: (
                calls.append(("request", operation)) or ({}
                    if operation == "publish" else next(polls))),
            1,
            lambda endpoints, **kwargs: (
                calls.append(("endpoints", set(endpoints), kwargs)) or nullcontext()),
            lambda addresses: (
                calls.append(("addresses", set(addresses))) or nullcontext()),
        )

        self.assertEqual(exchange.exchange("v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"), "answer")
        self.assertEqual(calls[:4], [
            ("request", "publish"),
            ("request", "poll"),
            ("addresses", {"188.27.131.250"}),
            ("request", "poll"),
        ])
        self.assertEqual(calls[4], (
            "endpoints", {("188.27.131.250", 62134)},
            {"include_addresses": False}))

    def test_dynamic_media_authorization_tracks_both_endpoint_and_reflexive_ip(self):
        network = object.__new__(WindowsLeaseNetwork)
        network.table = "pcg_test"
        network.assert_lease = Mock()
        network.execute = Mock()

        with network.permit_media_endpoints((("188.27.131.250", 62134),)):
            pass

        self.assertEqual(network.execute.call_args_list, [
            call("nft", "add", "element", "inet", "pcg_test", "browser_ip",
                 "{", "188.27.131.250", "}"),
            call("nft", "add", "element", "inet", "pcg_test", "browser_udp",
                 "{", "188.27.131.250", ".", "62134", "}"),
            call("nft", "delete", "element", "inet", "pcg_test", "browser_udp",
                 "{", "188.27.131.250", ".", "62134", "}"),
            call("nft", "delete", "element", "inet", "pcg_test", "browser_ip",
                 "{", "188.27.131.250", "}"),
        ])

    def test_portable_password_is_stable_and_used_for_enrollment(self):
        with TemporaryDirectory() as directory:
            volume = object.__new__(WindowsProfileVolume)
            volume.disk = Path(directory) / "profile.qcow2"
            first = volume.seat_password()
            self.assertEqual(first, volume.seat_password())
            self.assertGreaterEqual(len(first), 12)
            self.assertEqual((Path(directory) / "seat-password").stat().st_mode & 0o777, 0o600)

        guest = Mock()
        guest.enroll_account.return_value = False
        volume = Mock()
        volume.seat_password.return_value = "stable-seat-password"
        lease = WindowsWarmLease(
            SimpleNamespace(guest=guest), uuid4(), 1, "pcg-client",
            volume, False, 730, None)
        lease.enroll()
        volume.seat_password.assert_called_once_with()
        guest.enroll_account.assert_called_once_with(1, "stable-seat-password")

    def test_warm_library_keeps_the_backing_chain_when_attached(self):
        with TemporaryDirectory() as directory:
            base = Path(directory) / "cs2.qcow2"
            base.touch()
            base.chmod(0o444)
            image = {
                "format": "qcow2",
                "virtual-size": 128849018880,
                "format-specific": {"data": {"corrupt": False}},
            }
            qmp = Mock()
            with patch("windows_warm_runtime.subprocess.check_output",
                       return_value=json.dumps(image).encode()), \
                    patch("windows_warm_runtime.subprocess.run"), \
                    patch("windows_warm_runtime.os.chown"), \
                    patch.object(Path, "chmod"):
                library = WindowsWarmLibrary(
                    Path(directory) / "qmp.sock", Path(directory) / "agent.sock",
                    base, app_id=730, writable=True, workspace=Path(directory),
                    bus="warmusb.0", qemu_uid=123, qemu_gid=456,
                    verify_owner=Mock(), qmp=qmp)
                library.attach()

            blockdev = qmp.call_args_list[0]
            self.assertEqual(blockdev.args[:2], (Path(directory) / "qmp.sock", "blockdev-add"))
            self.assertNotIn("backing", blockdev.args[2])
            self.assertEqual(blockdev.args[2]["file"]["filename"], str(library.image))
            self.assertTrue(qmp.call_args_list[1].args[2]["removable"])

    def test_warm_library_attaches_as_nvme_when_a_storage_port_is_configured(self):
        with TemporaryDirectory() as directory:
            base = Path(directory) / "gta.qcow2"
            base.touch()
            base.chmod(0o444)
            image = {
                "format": "qcow2",
                "virtual-size": 138000000000,
                "format-specific": {"data": {"corrupt": False}},
            }
            qmp = Mock()
            with patch("windows_warm_runtime.subprocess.check_output",
                       return_value=json.dumps(image).encode()), \
                    patch("windows_warm_runtime.subprocess.run"), \
                    patch("windows_warm_runtime.os.chown"), \
                    patch.object(Path, "chmod"):
                library = WindowsWarmLibrary(
                    Path(directory) / "qmp.sock", Path(directory) / "agent.sock",
                    base, app_id=271590, writable=True, workspace=Path(directory),
                    bus="warm-library", qemu_uid=123, qemu_gid=456,
                    verify_owner=Mock(), qmp=qmp)
                library.attach()

            self.assertEqual(
                [entry.args[1] for entry in qmp.call_args_list],
                ["blockdev-add", "device_add"],
            )
            controller = qmp.call_args_list[1].args[2]
            self.assertEqual((controller["driver"], controller["bus"]),
                             ("nvme", "warm-library"))
            self.assertEqual(controller["drive"], library.node)

    def test_warm_library_fast_detach_retires_only_its_disposable_overlay(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            overlay_parent = root / "warm-games"
            overlay_parent.mkdir()
            overlay = overlay_parent / "gta.qcow2.123.qcow2"
            overlay.touch()
            library = object.__new__(WindowsWarmLibrary)
            library.qmp_path = root / "qmp.sock"
            library.agent_path = root / "agent.sock"
            library.device = "pcg-warm-game-ctrl"
            library.node = "pcg-warm-game"
            library.overlay = overlay
            library.attached = True
            library.nvme = False
            library.verify_owner = Mock()
            library.qmp = Mock()

            with patch("windows_warm_runtime.ready_agent") as guest_agent:
                library.detach()

            guest_agent.assert_not_called()
            self.assertEqual(
                [call.args[1:] for call in library.qmp.call_args_list],
                [
                    ("device_del", {"id": "pcg-warm-game-ctrl"}),
                    ("blockdev-del", {"node-name": "pcg-warm-game"}),
                ],
            )
            self.assertFalse(overlay.exists())
            self.assertFalse(overlay_parent.exists())
            self.assertFalse(library.attached)

    def test_warm_nvme_detach_offlines_guest_before_device_removal(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            library = object.__new__(WindowsWarmLibrary)
            library.qmp_path = root / "qmp.sock"
            library.agent_path = root / "agent.sock"
            library.device = "pcg-warm-game-ctrl"
            library.node = "pcg-warm-game"
            library.overlay = None
            library.attached = True
            library.nvme = True
            library.serial = "pcg-games"
            library.verify_owner = Mock()
            library.qmp = Mock()
            library.qmp.side_effect = [
                {},
                RuntimeError("Node pcg-warm-game is in use"),
                {},
            ]
            with patch("windows_warm_runtime.ready_agent",
                       return_value=nullcontext(Mock())), \
                    patch("windows_warm_runtime.powershell",
                          side_effect=["WARM_GAME_OFFLINE", "WARM_GAME_REMOVED"]) as guest:
                library.detach()
            self.assertIn("Set-Disk -Number", guest.call_args_list[0].args[1][-1])
            self.assertEqual(
                library.qmp.call_args_list[0].args[1:],
                ("device_del", {"id": "pcg-warm-game-ctrl"}),
            )
            self.assertFalse(library.attached)

    def test_warm_disk_detach_rejects_an_online_guest_disk(self):
        with TemporaryDirectory() as directory:
            library = object.__new__(WindowsWarmLibrary)
            library.qmp_path = Path(directory) / "qmp.sock"
            library.agent_path = Path(directory) / "agent.sock"
            library.device = "pcg-warm-game-ctrl"
            library.node = "pcg-warm-game"
            library.overlay = None
            library.attached = True
            library.nvme = True
            library.serial = "pcg-games"
            library.verify_owner = Mock()
            library.qmp = Mock()
            with patch("windows_warm_runtime.ready_agent",
                       return_value=nullcontext(Mock())), \
                    patch("windows_warm_runtime.powershell",
                          return_value="WARM_GAME_ONLINE"):
                with self.assertRaisesRegex(RuntimeError, "did not take"):
                    library.detach()
            library.qmp.assert_not_called()

    def test_gta_launch_uses_the_official_steam_handoff(self):
        from types import SimpleNamespace
        from windows_warm_guest import _CustomerLease

        runtime = Mock()
        sender = Mock()
        interactive = Mock()
        interactive.start.return_value = True
        host = SimpleNamespace(runtime=runtime, egress=IPv4Network("172.31.22.0/30"),
                               games={3240220: {}})
        lease = _CustomerLease(host, uuid4(), 1, "pcg-client", False)
        lease.sender = sender
        lease.interactive = interactive
        lease.restore_verified = True
        sender.wait_for_gta_content.return_value = "GTA_CONTENT_READY:4:0/0"

        self.assertTrue(lease.launch_game())
        sender.trigger_gta_update.assert_called_once_with()
        self.assertEqual(sender.wait_for_gta_content.call_count, 2)
        sender.revert_gta_sdk_manifest.assert_called_once_with()
        sender.prepare_gta_prerequisites.assert_not_called()
        sender.launch_gta_executable.assert_not_called()
        interactive.start.assert_called_once_with(lease.session, lease.token, runtime)

    def test_warm_library_accepts_only_the_approved_delta_backing(self):
        with TemporaryDirectory() as directory:
            base = Path(directory) / "steam-library.qcow2"
            base.touch()
            base.chmod(0o444)
            delta = Path(directory) / "steam-library-warframe-delta.qcow2"
            delta.touch()
            delta.chmod(0o444)
            delta_info = {
                "format": "qcow2",
                "virtual-size": 979252543488,
                "backing-filename": str(base),
                "backing-filename-format": "qcow2",
                "format-specific": {"data": {"corrupt": False}},
            }
            base_info = {
                "format": "qcow2",
                "virtual-size": 979252543488,
                "format-specific": {"data": {"corrupt": False}},
            }
            responses = [json.dumps(delta_info).encode(), json.dumps(base_info).encode()]
            with patch("windows_warm_runtime.subprocess.check_output", side_effect=responses), \
                    patch("windows_warm_runtime.subprocess.run") as run, \
                    patch("windows_warm_runtime.os.chown"), \
                    patch.object(Path, "chmod"):
                library = WindowsWarmLibrary(
                    Path(directory) / "qmp.sock", Path(directory) / "agent.sock",
                    delta, app_id=230410, writable=True, workspace=Path(directory),
                    bus="warm-library", qemu_uid=123, qemu_gid=456,
                    verify_owner=Mock(), backing_library=base,
                    backing_sha256="a" * 64)
            create = run.call_args.args[0]
            self.assertEqual(create[7], "-b")
            self.assertEqual(create[8], str(delta))
            self.assertEqual(create[-1], str(delta_info["virtual-size"]))

    def test_warm_library_rejects_backed_image_without_an_approved_base(self):
        with TemporaryDirectory() as directory:
            image = Path(directory) / "delta.qcow2"
            image.touch()
            image.chmod(0o444)
            details = {
                "format": "qcow2",
                "virtual-size": 979252543488,
                "backing-filename": str(Path(directory) / "base.qcow2"),
                "backing-filename-format": "qcow2",
                "format-specific": {"data": {"corrupt": False}},
            }
            with patch("windows_warm_runtime.subprocess.check_output",
                       return_value=json.dumps(details).encode()):
                with self.assertRaisesRegex(ValueError, "approved backing"):
                    WindowsWarmLibrary(
                        Path(directory) / "qmp.sock", Path(directory) / "agent.sock",
                        image, app_id=230410, writable=True,
                        workspace=Path(directory), bus="warm-library",
                        qemu_uid=123, qemu_gid=456, verify_owner=Mock())

    def test_warm_lease_binds_profile_and_hotplugs_the_selected_game(self):
        runtime = SimpleNamespace(
            sockets=Path("/unused"), directory=Path("/unused"), active_session=None)
        network = Mock()
        network.saves.return_value = nullcontext()
        guest = Mock()
        guest.prepare.return_value = True
        guest.cleanup.return_value = True
        host = SimpleNamespace(
            verify_owner=Mock(), idle_username="pcg-idle", runtime=runtime,
            active_session=None, subnet=IPv4Network("172.31.22.0/30"),
            guest=guest, save_upstream=Mock())
        volume = Mock()
        library = Mock()
        lease = WindowsWarmLease(
            host, uuid4(), 1, "pcg-client", volume, False, 730, library)

        with patch("windows_warm_runtime.WindowsLeaseNetwork", return_value=network):
            sender, returned = lease.prepare()

        self.assertIs(returned, network)
        self.assertEqual(sender.app_id, 730)
        library.attach.assert_called_once_with()
        volume.bind_user_profile.assert_called_once_with("pcg-client", bind=True)
        volume.switch_console.assert_called_once_with(
            "pcg-idle", "pcg-client", portable_target=True, reboot=False)
        volume.verify_user_profile.assert_called_with("pcg-client", portable=True)
        guest.prepare.assert_called_once_with(
            lease.session, 1, "pcg-client", False, 730)

        self.assertTrue(lease.cleanup())
        library.detach.assert_called_once_with()
        volume.switch_console.assert_called_with(
            "pcg-client", "pcg-idle", portable_target=False, reboot=False)
        volume.bind_user_profile.assert_called_with("pcg-client", bind=False)
        guest.cleanup.assert_called_once_with(
            lease.session, 1, "pcg-client", False, 730)

    def test_warm_lease_reuses_the_attached_prewarm_library(self):
        runtime = SimpleNamespace(
            sockets=Path("/unused"), directory=Path("/unused"), active_session=None)
        network = Mock()
        network.saves.return_value = nullcontext()
        guest = Mock()
        guest.prepare.return_value = True
        host = SimpleNamespace(
            verify_owner=Mock(), idle_username="pcg-idle", runtime=runtime,
            active_session=None, subnet=IPv4Network("172.31.22.0/30"),
            guest=guest, save_upstream=Mock())
        volume = Mock()
        library = Mock(attached=True)
        lease = WindowsWarmLease(
            host, uuid4(), 1, "pcg-client", volume, False, 3240220, library)

        with patch("windows_warm_runtime.WindowsLeaseNetwork", return_value=network):
            lease.prepare()

        library.attach.assert_not_called()

    def test_synthetic_pattern_lease_binds_profile_without_a_game_library(self):
        runtime = SimpleNamespace(
            sockets=Path("/unused"), directory=Path("/unused"), active_session=None)
        network = Mock()
        network.saves.return_value = nullcontext()
        guest = Mock()
        pattern_sender = Mock()
        pattern_sender.stop.return_value = True
        guest.prepare_pattern.return_value = pattern_sender
        host = SimpleNamespace(
            verify_owner=Mock(), idle_username="pcg-idle", runtime=runtime,
            active_session=None, subnet=IPv4Network("172.31.22.0/30"),
            guest=guest, save_upstream=Mock())
        volume = Mock()
        session = uuid4()
        lease = WindowsWarmLease(
            host, session, 1, "pcg-client", volume, False, 3240220, None)

        with patch("windows_warm_runtime.WindowsLeaseNetwork", return_value=network):
            sender, returned = lease.prepare_pattern()

        self.assertIs(sender, pattern_sender)
        self.assertIs(returned, network)
        guest.prepare_pattern.assert_called_once_with(
            session, 1, "pcg-client", 3240220, None)
        volume.bind_user_profile.assert_called_once_with("pcg-client", bind=True)
        volume.switch_console.assert_called_once_with(
            "pcg-idle", "pcg-client", portable_target=True, reboot=False)
        self.assertTrue(lease.cleanup())
        pattern_sender.stop.assert_called_once_with()

    def test_guest_prewarms_reusable_capture_tasks_and_gta_prerequisites(self):
        runtime = SimpleNamespace(gta_prerequisites_ready=False)
        guest = object.__new__(WindowsWarmGuest)
        guest.runtime = runtime
        guest.username_value = "pcg-client"
        guest.games = {3240220: {}}
        guest.verify_owner = Mock()
        sender = Mock(runtime=runtime, username="pcg-client", app_id=3240220)

        with patch.object(guest, "_ensure_customer_tasks") as tasks:
            guest.prewarm(sender, gta_prerequisites=True)

        sender.install_capture_scripts.assert_called_once_with(story_mode=True)
        tasks.assert_called_once_with(sender)
        sender.prepare_gta_prerequisites.assert_called_once_with()
        self.assertTrue(runtime.gta_prerequisites_ready)
        guest.verify_owner.assert_called_once_with()

    def test_guest_prewarm_rejects_another_runtime(self):
        guest = object.__new__(WindowsWarmGuest)
        guest.runtime = Mock()
        guest.username_value = "pcg-client"
        guest.games = {3240220: {}}
        guest.verify_owner = Mock()
        sender = Mock(runtime=Mock(), username="pcg-client", app_id=3240220)

        with self.assertRaisesRegex(RuntimeError, "another Windows seat"):
            guest.prewarm(sender, gta_prerequisites=True)

    def test_cached_customer_tasks_skip_the_guest_agent_round_trip(self):
        guest = object.__new__(WindowsWarmGuest)
        guest.runtime = SimpleNamespace(sockets=Path("/unused"))
        guest.username_value = "pcg-client"
        names = (
            "Control-CustomerGta.ps1", "Start-QAGame.ps1", "Get-QAGameImage.ps1",
            "Get-CustomerStreamWindow.ps1", "Observe-CustomerWindow.ps1",
            "QAPilotSendInput.cs", "PilotGst.cs", "CustomerConsole.cs",
            "Test-QAWebRtc.ps1", "Run-QAPilotInput.ps1", "Test-QAGraphics.ps1",
            "Register-CustomerGtaTasks.ps1",
        )
        from hashlib import sha256
        root = Path("guest/windows")
        identity = sha256(b"".join(
            name.encode() + b"\0" + (root / name).read_bytes() for name in sorted(names)
        )).hexdigest()
        guest.runtime.customer_tasks_state = (identity, "pcg-client")
        sender = Mock()

        with patch("windows_warm_guest.ready_agent") as agent:
            self.assertEqual(guest._ensure_customer_tasks(sender), identity)

        agent.assert_not_called()
        sender.invoke.assert_not_called()

    def test_cs2_warm_guest_uses_the_portable_steam_and_writable_overlay(self):
        runtime = Mock()
        sender = Mock()
        sender.mount_standard_library.return_value = True
        interactive = Mock()
        interactive.start_steam.return_value = True
        game = {
            "library": Path("/game/cs2.qcow2"),
            "build": "27045800",
            "executable_sha256": "a" * 64,
            "writable": True,
        }
        host = SimpleNamespace(
            runtime=runtime, egress=IPv4Network("172.31.22.0/30"), games={730: game})
        lease = _CS2CustomerLease(
            host, uuid4(), 1, "pcg-client", False, app_id=730)
        lease.sender = sender
        lease.interactive = interactive

        self.assertTrue(lease.prepare())
        sender.install_capture_scripts.assert_called_once_with()
        sender.mount_standard_library.assert_called_once_with(
            "27045800", "a" * 64)
        interactive.start_steam.assert_called_once_with(runtime)

        sender.launch_authenticated_game.return_value = "CS2_LAUNCH_DISPATCHED"
        self.assertTrue(lease.launch_game())

    def test_standard_catalog_game_uses_its_own_reviewed_library(self):
        runtime = Mock()
        sender = Mock()
        sender.mount_standard_library.return_value = True
        sender.launch_authenticated_game.return_value = "STEAM_LAUNCH_DISPATCHED"
        interactive = Mock()
        interactive.start_steam.return_value = True
        game = {
            "library": Path("/game/rdr2.qcow2"),
            "build": "13773296",
            "executable_sha256": "b" * 64,
            "writable": True,
        }
        host = SimpleNamespace(
            runtime=runtime, egress=IPv4Network("172.31.22.0/30"), games={1174180: game})
        lease = _CS2CustomerLease(
            host, uuid4(), 1, "pcg-client", False, app_id=1174180)
        lease.sender = sender
        lease.interactive = interactive

        self.assertTrue(lease.prepare())
        sender.mount_standard_library.assert_called_once_with(
            "13773296", "b" * 64)
        self.assertTrue(lease.launch_game())

    @patch("windows_warm_guest.sleep")
    def test_standard_catalog_retries_a_transient_storage_error(self, _sleep):
        runtime = Mock()
        sender = Mock()
        sender.mount_standard_library.side_effect = [
            RuntimeError("CATALOG_LIBRARY_ERROR: Not Supported"),
            True,
        ]
        sender.launch_authenticated_game.return_value = "STEAM_LAUNCH_DISPATCHED"
        interactive = Mock()
        interactive.start_steam.return_value = True
        game = {
            "library": Path("/game/rdr2.qcow2"),
            "build": "13773296",
            "executable_sha256": "b" * 64,
            "writable": True,
        }
        host = SimpleNamespace(
            runtime=runtime, egress=IPv4Network("172.31.22.0/30"), games={1174180: game})
        lease = _CS2CustomerLease(
            host, uuid4(), 1, "pcg-client", False, app_id=1174180)
        lease.sender = sender
        lease.interactive = interactive

        self.assertTrue(lease.prepare())
        self.assertEqual(sender.mount_standard_library.call_count, 2)
