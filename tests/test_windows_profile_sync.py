from pathlib import Path
import tempfile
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
            self.assertEqual(calls[0][0], "rsync")
            self.assertIn(".incoming-rig1-7-", calls[0][2])


if __name__ == "__main__":
    unittest.main()
