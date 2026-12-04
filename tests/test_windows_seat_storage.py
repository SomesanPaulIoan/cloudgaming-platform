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

    def test_readonly_game_release_requires_only_a_system_overlay(self):
        session = uuid4()
        seat = self.storage.prepare("01", session, "base", "v1", readonly_games=True)
        self.assertEqual((seat / "games-release").read_text(), "v1\n")
        self.assertEqual(len(self.storage.report()["overlays"]), 1)
        self.assertEqual(self.storage.prepare("01", session, "base", "v1", readonly_games=True), seat)
        with self.assertRaises(ValueError):
            self.storage.prepare("01", session, "base", "v1")
        self.storage.reset_after_cleanup("01", session, cleanup_verified=True)
        self.assertFalse(seat.exists())

    def test_profile_follows_user_between_slots_and_is_fenced_until_cleanup(self):
        user, other_user = uuid4(), uuid4()
        first, second = uuid4(), uuid4()
        private_save = self.storage.profile(user) / "save.dat"
        private_save.write_bytes(b"user A progress")

        def prepare(slot, session):
            try:
                return self.storage.prepare(slot, session, "base", "v1", user=user)
            except RuntimeError as error:
                self.assertIn("already assigned", str(error))
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            paths = list(pool.map(lambda args: prepare(*args), [("01", first), ("02", second)]))
        self.assertEqual(sum(path is not None for path in paths), 1)
        selected = 0 if paths[0] is not None else 1
        slot, session = [("01", first), ("02", second)][selected]
        next_slot = ["02", "01"][selected]
        self.assertEqual(prepare(slot, session), paths[selected])
        with self.assertRaisesRegex(ValueError, "different profile"):
            self.storage.prepare(slot, session, "base", "v1", user=other_user)
        with self.assertRaises(ValueError):
            self.storage.reset_after_cleanup(slot, session, cleanup_verified=False)
        self.assertIsNone(prepare(next_slot, uuid4()))

        self.storage.reset_after_cleanup(slot, session, cleanup_verified=True)
        self.assertIsNotNone(prepare(next_slot, uuid4()))
        self.storage.prepare(slot, uuid4(), "base", "v1", user=other_user)
        self.assertFalse((self.storage.profile(other_user) / private_save.name).exists())
        self.assertEqual(private_save.read_bytes(), b"user A progress")
