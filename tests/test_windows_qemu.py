"""Verify Windows launcher ownership and fail-closed seat boundaries."""
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from windows_qemu import CPU, WindowsQemuLauncher, command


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
