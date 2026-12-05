"""Verify Windows launcher ownership and fail-closed seat boundaries."""
from contextlib import nullcontext
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from windows_qemu import CPU, WindowsQemuLauncher, WindowsResources, command


class WindowsQemuTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.sockets = self.workspace / "qemu"
        self.sockets.mkdir(mode=0o700)
        self.session, self.token = uuid4(), uuid4()
        self.gpu = "0000:01:00.0"
        self.domain = SimpleNamespace(
            request=SimpleNamespace(guest="windows11", session=self.session, slot=SimpleNamespace(gpu=self.gpu),
                                    vcpus=8, ram_mib=16384),
            media_tap="pm000001000", egress_tap="pe000001000", pci_functions=(self.gpu, self.gpu[:-1] + "1"),
        )
        self.runtime = SimpleNamespace(directory=self.workspace, sockets=self.sockets,
                                       media_tap=self.domain.media_tap, egress_tap=self.domain.egress_tap,
                                       argv_prefix=("setpriv", "--no-new-privs"), egress_mac="52:54:00:72:31:01",
                                       game_disk=None, game_readonly=True)
        self.disk = self.workspace / "session.qcow2"
        self.disk.touch()
        (self.workspace / "vars.fd").touch()
        self.open_socket("tpm.sock")

    def open_socket(self, name):
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.sockets / name))

    def test_launch_arguments_include_windows_security_and_clock_without_host_display(self):
        args = command(self.domain, self.runtime, self.disk)
        self.assertIn("q35,accel=kvm,smm=on,hpet=off", args)
        self.assertIn(CPU, args)
        self.assertIn("tpm-crb,tpmdev=tpm0", args)
        self.assertTrue(any("readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd" in arg for arg in args))
        self.assertNotIn("-vnc", args)
        self.assertNotIn("user,id=qa", args)
        self.assertIn("none", args)
        self.assertEqual(args.count("-netdev"), 2)
        self.runtime.egress_tap = "otherTap"
        with self.assertRaisesRegex(RuntimeError, "TAPs"):
            command(self.domain, self.runtime, self.disk)

    def test_owned_vm_reconciliation_never_starts_a_second_qemu(self):
        self.open_socket("qmp.sock")
        resources = Mock()
        resources.prepare.return_value = self.runtime
        launcher = WindowsQemuLauncher(resources, seat=Mock(), save_qga=Mock())
        with patch.object(launcher, "qmp", return_value={"UUID": str(self.session)}), \
                patch("windows_qemu.subprocess.Popen") as spawn:
            launcher.start_or_reconcile(self.domain, self.token, self.disk)
        spawn.assert_not_called()
        with patch.object(launcher, "qmp", return_value={"UUID": str(uuid4())}):
            with self.assertRaisesRegex(RuntimeError, "ownership mismatch"):
                launcher.start_or_reconcile(self.domain, self.token, self.disk)

    def test_readonly_games_are_advertised_as_write_protected_usb_storage(self):
        image = self.workspace / "shared.qcow2"
        image.touch(mode=0o444)
        self.runtime.game_disk = image
        args = command(self.domain, self.runtime, self.disk)
        self.assertIn(f"if=none,id=games,format=qcow2,readonly=on,file={image}", args)
        self.assertIn("usb-storage,bus=games-usb.0,drive=games,serial=pcg-games", args)
        image.chmod(0o644)
        with self.assertRaisesRegex(RuntimeError, "library disk"):
            command(self.domain, self.runtime, self.disk)

    def test_warm_storage_uses_dedicated_pcie_root_ports(self):
        self.runtime.warm_storage_ports = ("warm-profile", "warm-library")
        args = command(self.domain, self.runtime, self.disk)
        self.assertIn("pcie-root-port,id=warm-profile,chassis=2", args)
        self.assertIn("pcie-root-port,id=warm-library,chassis=3", args)

    def test_cs2_overlay_is_hidden_at_boot_and_attached_only_to_the_verified_vm(self):
        overlay = self.workspace / "game.qcow2"
        overlay.touch()
        self.runtime.game_disk = overlay
        self.runtime.game_readonly = False
        self.runtime.defer_game_disk = True
        args = command(self.domain, self.runtime, self.disk)
        self.assertIn("qemu-xhci,id=cs2-library-usb", args)
        self.assertFalse(any(str(overlay) in arg for arg in args))
        with patch("windows_qemu.verify_windows_owner") as owner, patch.object(WindowsQemuLauncher, "qmp", autospec=True) as qmp:
            WindowsQemuLauncher.attach_cs2_library(self.runtime, self.session)
            WindowsQemuLauncher.attach_cs2_library(self.runtime, self.session)
        self.assertEqual(owner.call_count, 2)
        self.assertEqual([entry.args[1] for entry in qmp.call_args_list], ["blockdev-add", "device_add"])
        self.assertEqual(qmp.call_args.args[2]["bus"], "cs2-library-usb.0")

    def test_different_game_leases_share_the_account_directory(self):
        resources = object.__new__(WindowsResources)
        resources.profile_root = self.workspace
        resources.profile_accounts = frozenset({1, 157})
        resources.profile_leases = {}
        resources.setup_leases = set()
        same_account = uuid4()
        other_account = uuid4()
        unauthorized = uuid4()
        resources.select_profile(self.session, 1)
        resources.select_profile(same_account, 1)
        resources.select_profile(other_account, 157)
        resources.select_profile(unauthorized, 2)
        self.assertEqual(resources.profile_leases[self.session], self.workspace / "1")
        self.assertEqual(resources.profile_leases[same_account], self.workspace / "1")
        self.assertEqual(resources.profile_leases[other_account], self.workspace / "157")
        self.assertNotIn(unauthorized, resources.profile_leases)

    def test_persistent_shutdown_retries_inside_the_verified_guest(self):
        resources = object.__new__(WindowsResources)
        runtime = SimpleNamespace(directory=self.workspace / str(self.session), sockets=self.sockets,
                                  windows_profile=self.workspace / "profile", token=self.token,
                                  process=Mock())
        send = Mock()
        with patch("staging_ubuntu.UbuntuResources.wait_stopped", side_effect=[False, True]), \
                patch("windows_qemu.verify_windows_owner") as owner, \
                patch("windows_save_qga.agent", return_value=nullcontext(send)):
            self.assertTrue(resources.wait_stopped(runtime, self.token))
        owner.assert_called_once()
        operation, payload = send.call_args.args
        self.assertEqual(operation, "guest-exec")
        self.assertEqual(payload["arg"], ["/s", "/f", "/t", "0"])

    def test_save_only_after_stream_revoke_and_gta_exit_in_the_owned_vm(self):
        self.open_socket("qmp.sock")
        resources, seat, save_qga = Mock(), Mock(), Mock()
        resources.load.return_value = self.runtime
        seat.revoke.return_value = False
        launcher = WindowsQemuLauncher(resources, seat=seat, save_qga=save_qga)
        with patch.object(launcher, "qmp", return_value={"UUID": str(self.session)}):
            with self.assertRaisesRegex(RuntimeError, "revocation"):
                launcher.revoke_windows_stream_and_stop_game(self.session, self.token)
            seat.stop.assert_not_called()
            seat.revoke.return_value = True
            seat.stop.return_value = True
            launcher.revoke_windows_stream_and_stop_game(self.session, self.token)
            launcher.run_windows_powershell(self.session, self.token, ["fixed-script"])
        seat.stop.assert_called_once_with(self.session, self.token, self.runtime)
        save_qga.run_powershell.assert_called_once_with(self.session, self.token, ["fixed-script"])
