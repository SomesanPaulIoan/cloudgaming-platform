"""One-time audited cutover for the original Pearl deployment."""
import argparse
import csv
import fcntl
import hashlib
import http.client
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path


def docker(*args):
    return subprocess.check_output(["docker", *args], stderr=subprocess.DEVNULL, timeout=50)


class DockerConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(30)
        self.sock.connect("/var/run/docker.sock")


def create(name, payload):
    conn = DockerConnection("localhost", timeout=30)
    try:
        conn.request("POST", "/v1.49/containers/create?name=" + name,
                     json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 201:
            raise RuntimeError(f"Container creation rejected ({response.status})")
        return json.load(response)["Id"]
    finally:
        conn.close()


def verify(targets, timeout, *, require_shares=False):
    deadline = time.monotonic() + timeout
    consecutive = dict.fromkeys(targets, 0)
    accepted = set()
    while time.monotonic() < deadline:
        data = subprocess.check_output(
            ["nvidia-smi", "--query-compute-apps=gpu_uuid,pid", "--format=csv,noheader"],
            text=True, timeout=7)
        assigned = {}
        for gpu, pid in csv.reader(data.splitlines(), skipinitialspace=True):
            assigned.setdefault(gpu, set()).add(pid)
        for gpu, container in targets.items():
            pids = {line.strip() for line in docker("top", container, "-eo", "pid").decode().splitlines()[1:]}
            scope = {device for device, attached in assigned.items() if attached & pids}
            logs = subprocess.check_output(
                ["docker", "logs", "--since", "10m" if require_shares else "35s", "--tail", "700", container],
                stderr=subprocess.STDOUT, timeout=30,
            )
            rates = re.findall(rb'event=large\.progress .*?proof_per_sec="([0-9.]+) [A-Z]/s"', logs)
            if re.search(rb"event=submit\.ack [^\n]*accepted=true", logs):
                accepted.add(gpu)
            mining = scope == {gpu} and rates and float(rates[-1]) > 0
            consecutive[gpu] = consecutive[gpu] + 1 if mining else 0
        if min(consecutive.values()) >= 3 and (not require_shares or accepted == set(targets)):
            for gpu in targets:
                print(f"{gpu}: dedicated process and recent nonzero proof rate verified" + (", accepted share verified" if require_shares else ""), flush=True)
            return
        time.sleep(10)
    raise RuntimeError("Mining verification timed out")


def run(rig):
    layouts = {
        "rig1": {"17", "65", "b3", "b4"},
        "rig2": {"01", "81", "82", "c1", "c2"},
        "rig3": {"01", "41", "42", "81", "c1"},
        "rig4": {"01", "41", "42", "81", "c1"},
    }
    expected_slots = layouts[rig]
    if socket.gethostname().split(".")[0] != "pilot-ioan-somesan-rig-ai-" + rig[-1]:
        raise RuntimeError("Rig identity mismatch")
    if rig == "rig1":
        for unit in ("vastai.service", "vast_metrics.service"):
            state = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True)
            if state.stdout.strip() not in {"inactive", "failed", "unknown"}:
                raise RuntimeError(f"Unverified allocation: {unit}")
    original, = json.loads(docker("inspect", "pearl-miner"))
    cfg, host = original["Config"], original["HostConfig"]
    if not original["State"]["Running"] or original["Mounts"] or cfg["Volumes"]:
        raise RuntimeError("Unexpected original state or mounts")
    if (host["DeviceRequests"] != [{"Driver": "", "Count": -1, "DeviceIDs": None,
                                    "Capabilities": [["gpu"]], "Options": {}}]
            or host["Privileged"] or host["Devices"] or host["Binds"]
            or host["NetworkMode"] != "bridge" or host["PortBindings"]):
        raise RuntimeError("Unexpected original host configuration")
    slots = {}
    for gpu, bdf in csv.reader(subprocess.check_output(
            ["nvidia-smi", "--query-gpu=uuid,pci.bus_id", "--format=csv,noheader"],
            text=True, timeout=7).splitlines(), skipinitialspace=True):
        if not re.fullmatch(r"GPU-[\da-f-]{36}", gpu) or not re.fullmatch(r"[\dA-F]{8}:[\dA-F]{2}:[\dA-F]{2}\.0", bdf):
            raise RuntimeError("Unexpected GPU inventory")
        slots[gpu] = bdf[9:11].lower()
    if set(slots.values()) != expected_slots or len(slots) != len(expected_slots):
        raise RuntimeError("Unexpected bus layout")
    if rig in {"rig3", "rig4"}:
        miner_pids = {pid.strip() for pid in docker("top", "pearl-miner", "-eo", "pid").decode().splitlines()[1:]}
        attached = list(csv.reader(subprocess.check_output(
            ["nvidia-smi", "--query-compute-apps=gpu_uuid,pid", "--format=csv,noheader"],
            text=True, timeout=7).splitlines(), skipinitialspace=True))
        if {gpu for gpu, _ in attached} != set(slots) or any(pid.strip() not in
                miner_pids for _, pid in attached):
            raise RuntimeError("Unverified GPU allocation")
    backup_root = Path("/var/backups/private-cloud-gaming") if rig != "rig2" else Path("runtime")
    backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup = backup_root / time.strftime("pearl-backup-%Y%m%d-%H%M%S", time.gmtime())
    backup.mkdir(mode=0o700)
    (backup / "original-inspect.json").write_text(json.dumps(original, indent=2))
    with (backup / "original-filesystem.tar").open("xb") as archive:
        subprocess.run(["docker", "export", original["Id"]], stdout=archive, check=True, timeout=120)
        archive.flush()
        os.fsync(archive.fileno())
    with (backup / "original-filesystem.tar").open("rb") as archive:
        digest = hashlib.file_digest(archive, "sha256")
    (backup / "original-filesystem.sha256").write_text(digest.hexdigest() + "\n")
    print(f"Original backed up at {backup}", flush=True)
    if cfg["Cmd"].count("--gpu-devices") != 1 or cfg["Cmd"][cfg["Cmd"].index("--gpu-devices") + 1] != "all":
        raise RuntimeError("Unexpected original GPU argument")
    restart_policy = host["RestartPolicy"]
    policy = restart_policy["Name"] or "no"
    if policy == "on-failure" and restart_policy["MaximumRetryCount"]:
        policy += ":" + str(restart_policy["MaximumRetryCount"])
    ids = {}
    cutover = False
    try:
        for gpu, slot in slots.items():
            config = dict(cfg, Hostname="", Image=original["Image"])
            config["HostConfig"] = dict(host, DeviceRequests=[dict(host["DeviceRequests"][0],
                                                                   Count=0, DeviceIDs=[gpu])],
                                        RestartPolicy={"Name": "no", "MaximumRetryCount": 0})
            identifier = ids[gpu] = create("pearl-gpu-" + slot, config)
            clone, = json.loads(docker("inspect", identifier))
            for key in ("Env", "Cmd", "Entrypoint", "User", "WorkingDir"):
                if clone["Config"][key] != cfg[key]:
                    raise RuntimeError(f"Clone {key} mismatch")
            if clone["Mounts"] or clone["HostConfig"]["DeviceRequests"][0]["DeviceIDs"] != [gpu]:
                raise RuntimeError("Clone isolation mismatch")
        cutover = True
        if rig != "rig2":
            docker("update", "--restart=no", original["Id"])
        docker("stop", "--time", "20", original["Id"])
        for identifier in ids.values():
            docker("start", identifier)
        verify(ids, 210)
        if rig != "rig2":
            for identifier in ids.values():
                docker("update", "--restart=unless-stopped", identifier)
    except BaseException:
        for identifier in ids.values():
            docker("rm", "-f", identifier)
        if cutover:
            if rig != "rig2":
                docker("update", "--restart=" + policy, original["Id"])
            docker("start", original["Id"])
            print("Original container restarted", flush=True)
        raise
    (backup / "replacement-ids.json").write_text(json.dumps(ids, indent=2))
    print(f"Cutover verified on all {len(slots)} GPUs", flush=True)
    if rig in {"rig3", "rig4"}:
        verify(ids, 1200, require_shares=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rig", choices=("rig1", "rig2", "rig3", "rig4"), default="rig2")
    args = parser.parse_args()
    os.umask(0o077)
    lock_file = "/run/lock/private-cloud-gaming-pearl-migration.lock" if args.rig != "rig2" else "runtime/pearl-migration.lock"
    with Path(lock_file).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args.rig)
