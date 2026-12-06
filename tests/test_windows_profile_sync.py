from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from windows_profile_sync import ReplicatedPortableProfiles


class ProfileReplicationTests(unittest.TestCase):
    def test_rsync_retries_bounded_vanished_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            instance = object.__new__(ReplicatedPortableProfiles)
            instance.ssh_key = root / "key"
            instance.authority_user = "operator"
            instance.authority_host = "authority.example.test"
            results = [
                SimpleNamespace(returncode=24, stdout="vanished", stderr=""),
                SimpleNamespace(returncode=0, stdout="", stderr=""),
            ]
            with patch("windows_profile_sync.subprocess.run",
                       side_effect=results) as run, patch(
                           "windows_profile_sync.sleep") as pause:
                instance._rsync("source", "destination", pull=False)
            self.assertEqual(run.call_count, 2)
            pause.assert_called_once_with(2)

    def test_push_presees_remote_profile_for_block_delta(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            local = root / "local"
            authority = root / "authority"
            account = local / "7"
            account.mkdir(parents=True)
            (authority / "7").mkdir(parents=True)
            (account / "profile.qcow2").write_bytes(b"local")
            instance = object.__new__(ReplicatedPortableProfiles)
            instance.root = local
            instance.authority = authority
            instance.authority_host = "authority.example.test"
            instance.authority_user = "operator"
            instance.ssh_key = root / "key"
            instance.rig = "rig1"
            calls = []
            with patch("windows_profile_sync.subprocess.run") as run:
                instance._rsync = lambda source, destination, **kwargs: calls.append(
                    ("rsync", source, destination))
                instance._push(7)
            commands = [call.args[0] for call in run.call_args_list]
            seed = next(command for command in commands
                        if len(command) >= 6 and "reflink=auto" in command[-1])
            self.assertIn("cp -a --reflink=auto", seed[-1])
            self.assertIn("! -name", seed[-1])
            self.assertIn("profile-pre-repair-*.qcow2", seed[-1])
            source = Path(__file__).resolve().parents[1].joinpath(
                "windows_profile_sync.py").read_text(encoding="utf-8")
            self.assertIn('command.insert(command.index("--partial") + 1, "--inplace")',
                          source)
            self.assertIn('"--delete-excluded"', source)
            self.assertIn('"profile-pre-repair-*.qcow2"', source)
            self.assertEqual(calls[0][0], "rsync")
            self.assertIn(".incoming-rig1-7-", calls[0][2])

    def test_pull_skips_unchanged_revision_without_rehashing_the_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "7"
            target.mkdir()
            (target / "profile.qcow2").write_bytes(b"profile")
            revision = "3ca6e2d8-2ff5-4eb9-968b-ff5d2df9aa9f"
            (root / ".revision-7").write_text(revision + "\n")
            instance = object.__new__(ReplicatedPortableProfiles)
            instance.root = root
            instance._remote_revision = lambda account: revision
            instance._remote_fingerprint = lambda account: self.fail(
                "matching revisions must not inspect profile metadata")
            instance._rsync = lambda *args, **kwargs: self.fail(
                "matching revisions must not copy the profile")
            instance._remote_profile = lambda account: target
            instance._ssh = lambda *args: ("ssh",)
            with patch("windows_profile_sync.subprocess.run",
                       return_value=SimpleNamespace(returncode=0)):
                self.assertTrue(instance._pull(7))

    def test_pull_promotes_changed_profile_and_records_authority_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "7"
            target.mkdir()
            (target / "profile.qcow2").write_bytes(b"old")
            (target / "profile-pre-repair-old.qcow2").write_bytes(b"backup")
            revision = "3ca6e2d8-2ff5-4eb9-968b-ff5d2df9aa9f"
            instance = object.__new__(ReplicatedPortableProfiles)
            instance.root = root
            instance.authority = root / "authority"
            instance.authority_host = "authority.example.test"
            instance.authority_user = "operator"
            instance.rig = "rig1"
            instance._remote_revision = lambda account: revision
            instance._remote_fingerprint = lambda account: "new:2"
            instance._remote_profile = lambda account: instance.authority / str(account)
            instance._ssh = lambda *args: ("ssh",)
            instance._directory = lambda path: None
            instance._write_remote_revision = lambda *args: self.fail(
                "an authority revision must not be overwritten")

            def sync_existing(account, parent, remote):
                self.assertEqual(account, 7)
                (parent / "profile.qcow2").write_bytes(b"new")

            instance._sync_existing_qcow = sync_existing
            with patch("windows_profile_sync.subprocess.run",
                       return_value=SimpleNamespace(returncode=0)):
                self.assertTrue(instance._pull(7))
            self.assertEqual((target / "profile.qcow2").read_bytes(), b"new")
            self.assertEqual((root / ".revision-7").read_text().strip(), revision)

    def test_existing_profile_uses_atomic_file_delta(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = root / "7" / "profile.qcow2"
            image.parent.mkdir()
            image.write_bytes(b"old")
            instance = object.__new__(ReplicatedPortableProfiles)
            instance.root = root
            instance.authority_host = "authority.example.test"
            instance.authority_user = "operator"
            calls = []
            instance._rsync = lambda source, destination, **kwargs: calls.append(
                (source, destination, kwargs))
            instance._sync_existing_qcow(7, root / "7", root / "authority" / "7")
            source, destination, options = calls[0]
            self.assertEqual(
                source,
                f"operator@authority.example.test:{root}/authority/7/profile.qcow2")
            self.assertEqual(destination, str(image))
            self.assertFalse(options["inplace"])
            self.assertEqual(options["extra"], ("--ignore-times",))

    def test_failed_profile_delta_leaves_the_existing_image_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = root / "7" / "profile.qcow2"
            image.parent.mkdir()
            image.write_bytes(b"old")
            instance = object.__new__(ReplicatedPortableProfiles)
            instance.authority_host = "authority.example.test"
            instance.authority_user = "operator"
            instance._rsync = Mock(side_effect=RuntimeError("delta failed"))
            with self.assertRaisesRegex(RuntimeError, "delta failed"):
                instance._sync_existing_qcow(
                    7, root / "7", root / "authority" / "7")
            self.assertEqual(image.read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
