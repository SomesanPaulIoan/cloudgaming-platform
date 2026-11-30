import base64
from contextlib import nullcontext
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from windows_save_qga import WindowsSaveQga


class WindowsSaveQgaTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)
        for name in ("qmp.sock", "agent.sock"):
            server = socket.socket(socket.AF_UNIX)
            self.addCleanup(server.close)
            server.bind(str(self.path / name))
        self.session, self.token = uuid4(), uuid4()
        self.grant = "a" * 43
        self.issue = Mock(return_value=self.grant)
        self.adapter = WindowsSaveQga(Mock(return_value=SimpleNamespace(sockets=self.path)), self.issue)

    def test_provisions_acl_before_delivering_lease_grant_over_agent(self):
        commands = []

        def send(command, args):
            commands.append((command, args))
            if command == "guest-file-open":
                return 1
            if command == "guest-file-write":
                return {"count": len(base64.b64decode(args["buf-b64"]))}

        with patch("windows_save_qga.QemuLauncher.qmp", return_value={"UUID": str(self.session)}), \
                patch("windows_save_qga.powershell", return_value='{"status":"RESTORED","count":0}') as powershell, \
                patch("windows_save_qga.agent", side_effect=lambda path: nullcontext(send)):
            seat = self.adapter.prepare(self.session, self.token,
                r"C:\Users\pcg-fixture\Documents\Rockstar Games\GTAV Enhanced\Profiles",
                "https://controller.example/internal/game-save", "25971420")
            self.adapter.run_powershell(self.session, self.token, seat.args("Restore"))
            self.assertIn("Set-Acl", powershell.call_args_list[0].args[1][-1])
            self.assertNotIn(self.grant, repr(powershell.call_args_list))

        self.issue.assert_called_once_with(self.session, self.token)
        self.assertTrue(commands[4][1]["path"].endswith(r"\save-grant.txt"))
        self.assertEqual(base64.b64decode(commands[5][1]["buf-b64"]), self.grant.encode("ascii"))

    def test_refuses_ownership_mismatch_before_issuing_grant(self):
        with patch("windows_save_qga.QemuLauncher.qmp", return_value={"UUID": str(uuid4())}), \
                patch("windows_save_qga.powershell") as powershell:
            with self.assertRaisesRegex(RuntimeError, "ownership mismatch"):
                self.adapter.prepare(self.session, self.token,
                    r"C:\Users\pcg-fixture\Documents\Rockstar Games\GTAV Enhanced\Profiles",
                    "https://controller.example/internal/game-save", "25971420")
        self.issue.assert_not_called()
        powershell.assert_not_called()
