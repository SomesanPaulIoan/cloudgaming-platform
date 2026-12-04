"""Scoped PCI transitions for the Rig 4 pilot."""
from dataclasses import dataclass
import json
import os
from tempfile import NamedTemporaryFile
from uuid import UUID
from pathlib import Path
import subprocess
import time


from staging_topology import RIG_SLOTS, pci_blockers


PCI = Path("/sys/bus/pci")


def write(path, value):
    path.write_text(value + "\n")


@dataclass
class PilotGPU:
    bdf: str
    journal: Path | None = None
    rig: str = "rig4"
    approved_boot: bool = False

    def __post_init__(self):
        if self.bdf not in RIG_SLOTS.get(self.rig, {}):
            raise ValueError("GPU outside the reviewed pilot rig")
        if self.approved_boot and (self.rig, self.bdf) != ("rig1", "0000:65:00.0"):
            raise ValueError("Only the previously validated Rig 1 boot GPU can opt in")
        slot = RIG_SLOTS[self.rig][self.bdf]
        self.uuid, self.group = slot.uuid, slot.group
        self.miner = "pearl-gpu-" + self.bdf[5:7]
        self.detached = []
        self.node_mode = None
        self.egress_session = None
        self.miner_stopped = False
        self.restore_persistence = False
        self.reset_methods = None

    def persist(self):
        if self.journal is None:
            return
        with NamedTemporaryFile(dir=self.journal.parent, mode="w", delete=False) as pending:
            json.dump({"bdf": self.bdf, "miner_stopped": self.miner_stopped,
                       "detached": self.detached, "node_mode": self.node_mode,
                       "reset_methods": self.reset_methods,
                       "restore_persistence": self.restore_persistence,
                       "egress_session": str(self.egress_session) if self.egress_session else None}, pending)
            pending.flush()
            os.fsync(pending.fileno())
        os.replace(pending.name, self.journal)
        parent = os.open(self.journal.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)

    @classmethod
    def recover(cls, journal, *, rig="rig4", approved_boot=False):
        state = json.loads(journal.read_text())
        gpu = cls(state["bdf"], journal, rig, approved_boot=approved_boot)
        detached = [tuple(item) for item in state["detached"]]
        if detached != list(gpu.devices())[:len(detached)] or type(state["miner_stopped"]) is not bool:
            raise RuntimeError("Invalid recovery journal")
        mode = state.get("node_mode")
        if mode is not None and (not isinstance(mode, list) or len(mode) != 3
                                 or any(type(v) is not int or v < 0 for v in mode)
                                 or mode[2] > 0o777):
            raise RuntimeError("Invalid VFIO device permissions in recovery journal")
        gpu.node_mode = mode
        if state.get("egress_session"):
            gpu.egress_session = UUID(state["egress_session"])
        gpu.detached = detached
        gpu.miner_stopped = state["miner_stopped"]
        gpu.restore_persistence = state.get("restore_persistence", False)
        if type(gpu.restore_persistence) is not bool:
            raise RuntimeError("Invalid persistence mode in recovery journal")
        gpu.reset_methods = state.get("reset_methods")
        if gpu.reset_methods not in (None, "flr bus"):
            raise RuntimeError("Unexpected PCI reset methods in recovery journal")
        return gpu

    def devices(self):
        return ((self.bdf, "nvidia"), (self.bdf[:-1] + "1", "snd_hda_intel"))

    def preflight(self):
        for address, expected in self.devices():
            device = PCI / "devices" / address
            if (device / "driver").resolve(strict=True).name != expected:
                raise RuntimeError(f"{address} is not owned by {expected}")
            if (device / "iommu_group").resolve(strict=True).name != str(self.group):
                raise RuntimeError(f"{address} IOMMU group changed")
            if (device / "driver_override").read_text().strip() not in ("", "(null)"):
                raise RuntimeError(f"{address} already has a driver override")
        blockers = pci_blockers(PCI / "devices", self.bdf, RIG_SLOTS[self.rig][self.bdf], can_limit_reset=True,
                                allow_boot=self.approved_boot)
        if blockers:
            raise RuntimeError(f"{self.bdf}: {'; '.join(blockers)}")
        if self.approved_boot:
            self.check_headless_boot_gpu()

    def check_headless_boot_gpu(self):
        expected_parent = "0000:64:00.0"
        device = (PCI / "devices" / self.bdf).resolve(strict=True)
        siblings = {entry.name for entry in device.parent.glob("????:??:??.?") if entry.is_dir()}
        if device.parent.name != expected_parent or siblings != {bdf for bdf, _ in self.devices()}:
            raise RuntimeError("Boot GPU bridge differs from the validated topology")
        if (Path("/proc/fb").read_text().strip()
                or Path("/sys/class/vtconsole/vtcon0/name").read_text().strip() != "(S) dummy device"
                or any(Path("/sys/bus/platform/devices").glob("*framebuffer*"))):
            raise RuntimeError("Host boot GPU still has a framebuffer or console")
        for service in ("ssh.socket", "tailscaled"):
            subprocess.run(["systemctl", "is-active", "--quiet", service], check=True, timeout=5)

    def preflight_miner(self, *, running=True):
        self.preflight()
        raw = subprocess.check_output(["docker", "inspect", self.miner], timeout=10)
        container, = json.loads(raw)
        requests = container["HostConfig"]["DeviceRequests"]
        if (container["State"]["Running"] is not running or len(requests or []) != 1
                or requests[0].get("DeviceIDs") != [self.uuid] or requests[0].get("Count") != 0):
            raise RuntimeError(f"{self.miner}: unexpected miner state or device assignment for {self.uuid}")
        processes = subprocess.check_output([
            "nvidia-smi", "-i", self.bdf, "--query-compute-apps=pid", "--format=csv,noheader",
        ], text=True, timeout=10).split()
        if not running:
            if processes:
                raise RuntimeError(f"{self.bdf}: unexpected GPU compute holders")
            return
        if not processes or any(not pid.isdecimal() or container["Id"] not in
                                Path(f"/proc/{pid}/cgroup").read_text() for pid in processes):
            raise RuntimeError(f"{self.bdf}: unverified GPU compute holders")
        print(f"{self.bdf} {self.uuid}: compute holders belong to {self.miner}", flush=True)

    def detach(self, *, parked=False):
        self.preflight()
        information = Path("/proc/driver/nvidia/gpus") / self.bdf / "information"
        fields = dict((key.strip(), value.strip())
                      for key, sep, value in (line.partition(":") for line in information.read_text().splitlines())
                      if sep)
        minor = fields.get("Device Minor", "")
        if fields.get("GPU UUID") != self.uuid or not minor.isdecimal():
            raise RuntimeError(f"{self.bdf}: cannot verify the NVIDIA character device")
        # Mark cleanup ownership before initiating an external state change.
        self.miner_stopped = True
        self.persist()
        if not parked:
            subprocess.run(["docker", "stop", "-t", "10", self.miner], check=True, timeout=20)
        persistence = subprocess.check_output(
            ["nvidia-smi", "-i", self.bdf, "--query-gpu=persistence_mode", "--format=csv,noheader"],
            text=True, timeout=10).strip()
        if persistence not in {"Enabled", "Disabled"}:
            raise RuntimeError(f"{self.bdf}: unexpected NVIDIA persistence mode")
        if persistence == "Enabled":
            self.restore_persistence = True
            self.persist()
            subprocess.run(["nvidia-smi", "-i", self.bdf, "-pm", "0"], check=True, timeout=10)
        nodes = [Path("/dev") / f"nvidia{minor}"]
        if self.approved_boot:
            drm = PCI / "devices" / self.bdf / "drm"
            for pattern in ("card[0-9]*", "renderD*"):
                nodes.extend(Path("/dev/dri") / node.name for node in drm.glob(pattern)
                             if (node / "dev").is_file())
        audio = (PCI / "devices" / (self.bdf[:-1] + "1")).resolve(strict=True)
        for card in Path("/sys/class/sound").glob("card[0-9]*"):
            if (card / "device").resolve() == audio:
                suffix = card.name.removeprefix("card")
                nodes.extend(Path("/dev/snd").glob(f"*C{suffix}D*"))
                nodes.extend(Path("/dev/snd").glob(f"*C{suffix}"))
        if any(not node.is_char_device() for node in nodes):
            raise RuntimeError("Missing expected NVIDIA or audio device node")
        for _ in range(12):
            holders = subprocess.run(["fuser", "-v", *(str(node) for node in nodes)],
                                     capture_output=True, text=True, timeout=5)
            if holders.returncode == 1 and not (holders.stdout.strip() or holders.stderr.strip()):
                break
            time.sleep(1)
        else:
            raise RuntimeError(f"{self.bdf}: cannot confirm GPU/audio is free: "
                               f"{holders.stdout.strip()} {holders.stderr.strip()}")
        reset = PCI / "devices" / self.bdf / "reset_method"
        if reset.read_text().split() == ["flr", "bus"]:
            self.reset_methods = "flr bus"
            self.persist()
            write(reset, "flr")
        if reset.read_text().split() != ["flr"]:
            raise RuntimeError(f"{self.bdf}: FLR-only reset could not be enforced")
        for address, original in self.devices():
            device = PCI / "devices" / address
            self.detached.append((address, original))
            self.persist()
            write(device / "driver_override", "vfio-pci")
            write(device / "driver/unbind", address)
            write(PCI / "drivers_probe", address)
            if (device / "driver").resolve(strict=True).name != "vfio-pci":
                raise RuntimeError(f"{address}: VFIO bind did not complete")

    def restore(self, start_miner):
        # Called only after the owned VM is known to have exited.
        for address, original in reversed(self.detached):
            device = PCI / "devices" / address
            if (device / "iommu_group").resolve(strict=True).name != str(self.group):
                raise RuntimeError(f"{address}: IOMMU group changed during recovery")
            if (device / "driver_override").read_text().strip() not in ("", "(null)", "vfio-pci"):
                raise RuntimeError(f"{address}: unexpected driver override during recovery")
            driver = device / "driver"
            if driver.is_symlink() and driver.resolve().name != original:
                if driver.resolve().name != "vfio-pci":
                    raise RuntimeError(f"{address}: unexpected owner during rollback")
                write(driver / "unbind", address)
            write(device / "driver_override", "")
            if not driver.is_symlink():
                write(PCI / "drivers" / original / "bind", address)
            if driver.resolve(strict=True).name != original:
                raise RuntimeError(f"{address}: host driver recovery failed")
        self.detached.clear()
        self.persist()
        if self.reset_methods:
            reset = PCI / "devices" / self.bdf / "reset_method"
            write(reset, "default")
            current = reset.read_text().split()
            if current != self.reset_methods.split():
                if current != ["flr"]:
                    raise RuntimeError(f"{self.bdf}: unexpected reset configuration after recovery")
                print(f"{self.bdf}: kernel no longer advertises bus reset; FLR remains enabled", flush=True)
            self.reset_methods = None
            self.persist()
        if self.restore_persistence:
            subprocess.run(["nvidia-smi", "-i", self.bdf, "-pm", "1"], check=True, timeout=10)
            self.restore_persistence = False
            self.persist()
        if self.miner_stopped and start_miner is not None:
            identity = subprocess.check_output(
                ["nvidia-smi", "-i", self.bdf, "--query-gpu=uuid", "--format=csv,noheader"],
                text=True, timeout=15).strip()
            if identity != self.uuid:
                raise RuntimeError("Unexpected GPU after VFIO cleanup")
            start_miner(self.bdf)
            self.miner_stopped = False
            self.persist()
