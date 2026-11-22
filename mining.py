"""Per-GPU mining adapter. Invoke only while holding the rig's exclusive GPU lock."""
import json
import re
import subprocess


class DockerMiner:
    def __init__(self, name, gpu_uuid, independent):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name):
            raise ValueError("Invalid container name")
        if not re.fullmatch(r"GPU-[0-9a-fA-F-]{36}", gpu_uuid) or not independent:
            raise ValueError("An audited per-GPU miner is required")
        self.name = name
        self.gpu_uuid = gpu_uuid

    def _docker(self, *args):
        return subprocess.run(["/usr/bin/docker", *args], check=True, text=True,
                              capture_output=True, timeout=45).stdout

    def checked(self):
        entry, = json.loads(self._docker("container", "inspect", self.name))
        host = entry["HostConfig"]
        requests = host["DeviceRequests"] or []
        if (len(requests) != 1 or requests[0]["DeviceIDs"] != [self.gpu_uuid]
                or requests[0]["Count"] != 0 or host["Privileged"] or host.get("Devices")
                or host["RestartPolicy"]["Name"] not in ("", "no")):
            raise RuntimeError("Container is not exclusively scoped and controlled")
        return entry

    def stop(self):
        entry = self.checked()
        if entry["State"]["Running"]:
            self._docker("container", "stop", "--time", "15", entry["Id"])
        if self.checked()["State"]["Running"]:
            raise RuntimeError("Miner is still running")

    def start(self, verify_host_ownership):
        entry = self.checked()
        if not verify_host_ownership(self.gpu_uuid):
            raise RuntimeError("Host ownership or GPU health has not been verified")
        if not entry["State"]["Running"]:
            self._docker("container", "start", entry["Id"])
        state = self.checked()["State"]
        if not state["Running"] or state.get("Health", {}).get("Status") == "unhealthy":
            raise RuntimeError("Miner failed to become healthy")
