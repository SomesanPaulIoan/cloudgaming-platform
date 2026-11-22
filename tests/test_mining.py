import json
import unittest
from unittest.mock import patch

from mining import DockerMiner


class MiningTests(unittest.TestCase):
    def setUp(self):
        self.uuid = "GPU-00000000-0000-4000-8000-000000000002"
        self.miner = DockerMiner("miner-one", self.uuid, True)
        self.entry = dict(Id="container-id", State={"Running": False}, HostConfig={
            "DeviceRequests": [{"DeviceIDs": [self.uuid], "Count": 0}],
            "Privileged": False, "Devices": [], "RestartPolicy": {"Name": "no"}})

    def dispatch(self, *args):
        verb = args[1]
        if verb == "inspect":
            return json.dumps([self.entry])
        self.entry["State"]["Running"] = verb == "start"

    def test_independent_cycle(self):
        with patch.object(self.miner, "_docker", side_effect=self.dispatch):
            self.miner.start(lambda gpu: gpu == self.uuid)
            self.assertTrue(self.entry["State"]["Running"])
            self.miner.stop()
            self.assertFalse(self.entry["State"]["Running"])

    def test_refuses_multigpu_and_guest_ownership(self):
        with patch.object(self.miner, "_docker", side_effect=self.dispatch) as docker:
            with self.assertRaisesRegex(RuntimeError, "ownership"):
                self.miner.start(lambda _: False)
            self.entry["HostConfig"]["DeviceRequests"][0] = {"DeviceIDs": None, "Count": -1}
            with self.assertRaisesRegex(RuntimeError, "exclusively"):
                self.miner.stop()
            self.assertTrue(all(call.args[1] == "inspect" for call in docker.call_args_list))
