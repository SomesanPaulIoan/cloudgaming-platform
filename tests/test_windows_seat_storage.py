from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from uuid import uuid4

from windows_seat_storage import SeatStorage, info, qemu


@unittest.skipUnless(shutil.which("qemu-img") and shutil.which("qemu-io"), "requires QEMU tools")
class WindowsSeatStorageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.storage = SeatStorage(self.root)
        self.system = self.publish("system", "base", "0x3c")
        self.games = self.publish("games", "v1", "0x11")

    def io(self, image, *commands, readonly=False):
        args = ["qemu-io", "-f", "qcow2"]
        if readonly:
            args += ["-r"]
        for command in commands:
            args += ["-c", command]
        return subprocess.run([*args, str(image)], check=True, capture_output=True, text=True)

    def publish(self, kind, version, pattern):
        image = self.root / f"{kind}-{version}.qcow2"
        qemu("create", "-f", "qcow2", image, "32M")
        self.io(image, f"write -P {pattern} 0 4k")
        image.chmod(0o400)
        sha = hashlib.sha256(image.read_bytes()).hexdigest()
        return self.storage.publish(kind, version, image, sha)

    def test_shared_backing_with_isolated_concurrent_writes_and_update(self):
        first_session, second_session = uuid4(), uuid4()
        first = self.storage.prepare("01", first_session, "base", "v1")
        second = self.storage.prepare("02", second_session, "base", "v1")
        sizes_before = [item["allocated_bytes"] for item in self.storage.report()["overlays"]]
        self.assertLess(sum(sizes_before), 4 * 1024**2)

        def write(seat, pattern):
            image = seat / "games-overlay.qcow2"
            self.assertEqual(info(image)["full-backing-filename"], str(self.games))
            self.io(image, "read -P 0x11 0 4k", f"write -P {pattern} 0 4k", f"read -P {pattern} 0 4k")

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda row: write(*row), [(first, "0x22"), (second, "0x33")]))
        self.io(first / "games-overlay.qcow2", "read -P 0x22 0 4k")
        self.io(second / "games-overlay.qcow2", "read -P 0x33 0 4k")
        self.io(self.games, "read -P 0x11 0 4k", readonly=True)

        profile = self.storage.profile(uuid4())
        self.assertEqual(profile.stat().st_mode & 0o777, 0o700)
        save = profile / "save.dat"
        save.write_bytes(b"private save")
        staged = self.storage.stage_games_update("v2", "v1")
        self.assertFalse(info(staged).get("backing-filename"))
        self.io(staged, "read -P 0x11 0 4k", "write -P 0x44 0 4k")
        staged.chmod(0o400)
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        self.storage.publish("games", "v2", staged, digest)
        self.assertFalse(staged.exists())
        self.assertEqual(self.storage.prepare("01", first_session, "base", "v1"), first)
        with self.assertRaises(ValueError):
            self.storage.prepare("01", first_session, "base", "v2")
        with self.assertRaises(RuntimeError):
            self.storage.prepare("01", uuid4(), "base", "v2")
        with self.assertRaises(ValueError):
            self.storage.reset_after_cleanup("01", first_session, cleanup_verified=False)
        self.storage.reset_after_cleanup("01", first_session, cleanup_verified=True)
        replacement = self.storage.prepare("01", uuid4(), "base", "v2")
        self.io(replacement / "games-overlay.qcow2", "read -P 0x44 0 4k")
        self.io(second / "games-overlay.qcow2", "read -P 0x33 0 4k")
        self.assertEqual(save.read_bytes(), b"private save")
