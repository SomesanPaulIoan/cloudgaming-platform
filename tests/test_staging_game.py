from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from staging_game import allocate_game, inspect_base


@unittest.skipUnless(shutil.which("qemu-img") and shutil.which("qemu-io"), "requires QEMU disk tools")
class StagingGameTests(unittest.TestCase):
    def test_two_overlays_share_a_readonly_base_and_isolate_writes(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            base = directory / "base.qcow2"
            subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(base), "16M"], check=True)
            with self.assertRaisesRegex(ValueError, "immutable"):
                inspect_base(base)
            base.chmod(0o444)
            original = sha256(base.read_bytes()).digest()
            first, second = directory / "a", directory / "b"
            first.mkdir()
            second.mkdir()
            overlay_a = allocate_game(base, first)
            overlay_b = allocate_game(base, second)
            subprocess.run(["qemu-io", "-f", "qcow2", "-c", "write -P 0x5a 0 1M", str(overlay_a)],
                           check=True, capture_output=True)
            subprocess.run(["qemu-io", "-f", "qcow2", "-c", "read -P 0 0 1M", str(overlay_b)],
                           check=True, capture_output=True)
            self.assertEqual(sha256(base.read_bytes()).digest(), original)
            with self.assertRaises(FileExistsError):
                allocate_game(base, first)
