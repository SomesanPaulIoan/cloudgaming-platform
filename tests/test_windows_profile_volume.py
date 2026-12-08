from contextlib import nullcontext
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from windows_profile_volume import WindowsProfileVolume


class ProfileConsoleSwitchTests(unittest.TestCase):
    def setUp(self):
        self.volume = object.__new__(WindowsProfileVolume)
        self.volume.agent_path = Path("/runtime/agent.sock")
        self.volume.verify_owner = Mock()

    def test_token_error_1008_uses_the_verified_reboot_fallback(self):
        reboot = Mock(return_value="PORTABLE_CONSOLE_SWITCHED")
        self.volume._switch_console_reboot = reboot
        result = "PORTABLE_CONSOLE_ERROR: session-4-token-error-1008"
        with patch("windows_profile_volume.ready_agent",
                   return_value=nullcontext(Mock())), \
                patch("windows_profile_volume.WindowsSaveQga._write"), \
                patch("windows_profile_volume.powershell", return_value=result):
            switched = self.volume.switch_console(
                "pcg-idle", "pcg-client", portable_target=True)
        self.assertEqual(switched, "PORTABLE_CONSOLE_SWITCHED")
        reboot.assert_called_once_with(
            "pcg-idle", "pcg-client", portable_target=True)

    def test_other_console_errors_still_fail_closed(self):
        self.volume._switch_console_reboot = Mock()
        result = "PORTABLE_CONSOLE_ERROR: Unexpected console owner"
        with patch("windows_profile_volume.ready_agent",
                   return_value=nullcontext(Mock())), \
                patch("windows_profile_volume.WindowsSaveQga._write"), \
                patch("windows_profile_volume.powershell", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "Unexpected console owner"):
                self.volume.switch_console(
                    "pcg-idle", "pcg-client", portable_target=True)
        self.volume._switch_console_reboot.assert_not_called()

    def test_console_switch_timeout_uses_the_verified_reboot_fallback(self):
        reboot = Mock(return_value="PORTABLE_CONSOLE_SWITCHED")
        self.volume._switch_console_reboot = reboot
        with patch("windows_profile_volume.ready_agent",
                   return_value=nullcontext(Mock())), \
                patch("windows_profile_volume.WindowsSaveQga._write"), \
                patch("windows_profile_volume.powershell",
                      side_effect=TimeoutError("switch timed out")):
            switched = self.volume.switch_console(
                "pcg-idle", "pcg-client", portable_target=True)
        self.assertEqual(switched, "PORTABLE_CONSOLE_SWITCHED")
        reboot.assert_called_once_with(
            "pcg-idle", "pcg-client", portable_target=True)

    def test_lost_console_owner_uses_the_verified_reboot_fallback(self):
        reboot = Mock(return_value="PORTABLE_CONSOLE_SWITCHED")
        self.volume._switch_console_reboot = reboot
        with patch("windows_profile_volume.ready_agent",
                   return_value=nullcontext(Mock())), \
                patch("windows_profile_volume.WindowsSaveQga._write"), \
                patch("windows_profile_volume.powershell",
                      side_effect=RuntimeError("Unexpected console owner")):
            switched = self.volume.switch_console(
                "pcg-client", "pcg-idle", portable_target=False)
        self.assertEqual(switched, "PORTABLE_CONSOLE_SWITCHED")
        reboot.assert_called_once_with(
            "pcg-client", "pcg-idle", portable_target=False)

    def test_portable_steam_mode_retries_an_empty_qga_receipt(self):
        with patch("windows_profile_volume.ready_agent",
                   side_effect=[nullcontext(Mock()), nullcontext(Mock())]), \
                patch("windows_profile_volume.WindowsSaveQga._write"), \
                patch("windows_profile_volume.powershell",
                      side_effect=["", "PORTABLE_STEAM_DISABLED"]), \
                patch("windows_profile_volume.sleep"):
            self.volume.set_portable_steam(enabled=False, username="pcg-client")
        self.assertEqual(self.volume.verify_owner.call_count, 1)
