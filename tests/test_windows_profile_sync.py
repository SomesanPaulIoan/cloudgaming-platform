from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from windows_profile_sync import ReplicatedPortableProfiles


class ProfileReplicationTests(unittest.TestCase):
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
            source = Path(__file__).resolve().parents[1].joinpath(
                "windows_profile_sync.py").read_text(encoding="utf-8")
            self.assertIn('"--inplace", "--sparse"', source)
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


if __name__ == "__main__":
    unittest.main()
