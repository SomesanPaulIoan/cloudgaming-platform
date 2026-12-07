from hashlib import sha256
from pathlib import Path
import unittest
from zipfile import ZipFile


class WindowsVirtualDisplayCanaryTests(unittest.TestCase):
    def test_reviewed_driver_package_and_setup_invariants(self):
        archive = Path("guest/windows/assets/vdd-26.12.3-driver.zip")
        self.assertEqual(
            sha256(archive.read_bytes()).hexdigest(),
            "9238068c6288e05445381e7bfb111d71e1a554d44f5f9293d5156d181c83c066",
        )
        helper = Path("scripts/windows-vdd-canary.py").read_text()
        self.assertIn("SetupDiSetDeviceRegistryProperty", helper)
        self.assertIn('CharSet=CharSet.Unicode', helper)
        with ZipFile(archive) as package:
            self.assertIn(
                b"<D3D12SwapChain>true</D3D12SwapChain>",
                package.read("vdd_settings.xml"),
            )
        self.assertIn(
            b"<D3D12SwapChain>false</D3D12SwapChain>",
            helper.encode(),
        )
        self.assertIn("/disable-device", helper)
        self.assertIn("CustomerConsole]::Run", helper)

    def test_native_1440p_capture_and_sender_are_explicit(self):
        capture = Path("guest/windows/Test-QAWebRtc.ps1").read_text()
        sender = Path("windows_sender.py").read_text()
        self.assertIn('width=$PilotWidth,height=$PilotHeight', capture)
        self.assertIn("FitClient", capture)
        self.assertIn("The native 1440p customer display is unavailable.", capture)
        self.assertIn('media["PCG_CS2_WIDTH"] == 2560', sender)
        self.assertIn('args += " -UseWindowAdapter"', sender)


if __name__ == "__main__":
    unittest.main()
