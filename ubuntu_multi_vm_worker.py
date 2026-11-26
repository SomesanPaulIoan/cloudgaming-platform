"""Opt-in on-demand launcher and controller lifecycle."""
import asyncio
from contextlib import ExitStack, contextmanager
import fcntl
import grp
from ipaddress import IPv4Address, IPv4Network
import json
import logging
import os
from pathlib import Path
import pwd
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import UUID

from multi_vm import Budget, Request, Slot
from multi_vm_leases import LocalLeases
from staging_egress import QaUdpIngress
from staging_topology import QA_STREAM_TARGETS
from staging_game import inspect_base
from staging_qemu import QemuLauncher
from staging_topology import MULTI_VM_DISK_GIB, QA_NETEM_PROFILES, QA_VM_PROFILES, RIG_SLOTS, session_media_port, session_subnet
from staging_ubuntu import UbuntuResources, guest_command, probe_steam_network, verify_boot_stream, verify_gaming_isolation
from staging_vfio import PilotGPU
from vm import Image, validate_backing
from windows_storage import GIB, inspect_capacity
from windows_worker import UbuntuWorker

LIBRARY = Path("/var/lib/libvirt/images/gaming-pilot")
WORKSPACE = Path("/var/lib/pcg-vm")
BUILDS = {3240220: "25971420", 271590: "24129523"}
STOPPED = {"STOPPING", "CLEANING", "COMPLETED", "FAILED"}


def immutable(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o222:
        raise ValueError(f"Expected a root-owned immutable image at {path}")
    return path


class OnDemandUbuntu:
    def __init__(self, worker, bundle, *, golden=None, defer_pearl=False):
        if worker.rig not in RIG_SLOTS or os.geteuid():
            raise RuntimeError("Expected a privileged worker on a reviewed rig")
        self.worker = worker
        self.defer_pearl = defer_pearl
        self.bundle = bundle
        self.uid = pwd.getpwnam(worker.operator).pw_uid
        self.gid = grp.getgrnam("kvm").gr_gid
        self.disk_bytes = MULTI_VM_DISK_GIB[worker.rig] * GIB
        self.capacity = len(RIG_SLOTS[worker.rig])
        if worker.rig in {"rig2", "rig3"} and (not golden or not Path(golden).is_absolute()):
            raise ValueError("Configure the root-owned compact golden image")
        self.golden = immutable(Path(golden or (
            "/var/lib/pcg-rig-worker/staging-ubuntu-base.qcow2" if worker.rig == "rig1"
            else "/var/lib/pcg-rig-worker/template/golden.qcow2"
        )))
        validate_backing(Image("ubuntu", "24.04", self.golden, disk_bytes=self.disk_bytes))
        for slot, gpu in worker.devices.items():
            if self.device(slot).uuid != gpu:
                raise ValueError(f"Unexpected UUID assigned to slot {slot}")
        WORKSPACE.mkdir(mode=0o750, exist_ok=True)
        if WORKSPACE.is_symlink() or WORKSPACE.stat().st_uid or WORKSPACE.stat().st_mode & 0o027:
            raise RuntimeError("Expected a private root-owned multi-VM workspace")
        os.chown(WORKSPACE, 0, self.gid)
        os.chmod(WORKSPACE, 0o750)
        self.instance_lock = (WORKSPACE / ".worker.lock").open("ab")
        fcntl.flock(self.instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.sockets = Path(f"/run/user/{self.uid}/pcg-browser")
        metadata = self.sockets.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != self.uid or metadata.st_mode & 0o077:
            raise RuntimeError("Expected the existing private operator socket directory")
        self.leases = LocalLeases(
            WORKSPACE / "leases.db", Budget(self.capacity * 8, self.capacity * 16384,
                                              self.capacity * self.disk_bytes),
            self.golden, WORKSPACE, sysfs=Path("/sys/bus/pci/devices"), capacity=self.capacity,
            ubuntu_pilot=True, approved_boot_gpu="0000:65:00.0" if worker.allow_boot_gpu else None,
        )
        self.recovery_helper = bundle / "rig4-repair-pearl-cdi.py"
        helper = self.recovery_helper.lstat()
        if not stat.S_ISREG(helper.st_mode) or helper.st_uid or helper.st_mode & 0o022:
            raise RuntimeError("Expected the root-owned scoped Pearl recovery helper")

    def device(self, slot):
        bdf = f"0000:{slot}:00.0"
        gpu = PilotGPU(bdf, rig=self.worker.rig,
                       approved_boot=self.worker.allow_boot_gpu and slot == "65")
        gpu.journal = WORKSPACE / f"gpu-{gpu.group}.json"
        return gpu

    @staticmethod
    def settlement(slot):
        return WORKSPACE / f"settlement-{slot}.json"

    async def settle_pending(self, slot, uuid):
        path = self.settlement(slot)
        if not path.exists():
            return
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise RuntimeError("Invalid settlement checkpoint")
        pending = json.loads(path.read_text())
        sid = str(UUID(pending["session"]))
        result = pending["result"]
        if result not in {"COMPLETED", "FAILED"}:
            raise RuntimeError("Invalid settlement result")
        await asyncio.to_thread(self.finish_hardware, slot)
        await self.worker.api(uuid, "finalize", sid, result)
        path.unlink()

    def finish_hardware(self, slot):
        if self.clean(slot):
            return
        device = self.device(slot)
        with self.own_gpu(device):
            if any(request.slot.gpu == device.bdf for request, _, _ in self.leases.active()):
                raise RuntimeError("Settlement cannot proceed before cleanup")
            previous = PilotGPU.recover(device.journal, rig=self.worker.rig)
            if previous.bdf != device.bdf or previous.egress_session:
                raise RuntimeError("Settlement cannot recover resources owned by another lease")
            self.restore(previous)
        if not self.clean(slot):
            raise RuntimeError("GPU recovery remains incomplete")

    def record_settlement(self, slot, session, result):
        path = self.settlement(slot)
        if path.exists():
            raise RuntimeError("A previous settlement remains pending")
        pending = path.with_suffix(".new")
        with open(pending, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
            json.dump({"session": session, "result": result}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(path)
        fd = os.open(WORKSPACE, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def clean(self, slot):
        gpu = self.device(slot)
        if gpu.journal.exists():
            previous = PilotGPU.recover(gpu.journal, rig=self.worker.rig)
            if (previous.bdf != gpu.bdf or (previous.miner_stopped and not self.defer_pearl) or previous.detached
                    or previous.egress_session or previous.reset_methods or previous.restore_persistence):
                return False
        return not any(request.slot.gpu == gpu.bdf for request, _, _ in self.leases.active())

    def request(self, slot, session, hardware="8x16"):
        subnet = session_subnet(self.worker.rig, slot)
        vcpus, ram_mib = QA_VM_PROFILES[hardware]
        return Request(session, Slot(f"0000:{slot}:00.0", session_media_port(self.worker.rig, slot),
                                    IPv4Network(f"172.29.{subnet}.0/30"),
                                    IPv4Network(f"172.31.{subnet}.0/30")),
                       vcpus=vcpus, ram_mib=ram_mib, storage_bytes=self.disk_bytes)

    @contextmanager
    def own_gpu(self, gpu):
        # The legacy launcher uses this same file with an exclusive lock.
        with ExitStack() as stack:
            legacy = "private-cloud-gaming-network" if self.worker.rig == "rig2" else "pcg-remote-pci-check"
            locks = [(legacy, fcntl.LOCK_SH), (f"pcg-staging-vfio-{gpu.group}", fcntl.LOCK_EX)]
            if self.worker.rig == "rig2":
                locks.append((f"private-cloud-gaming-{gpu.bdf[5:7]}", fcntl.LOCK_EX))
            for name, flag in locks:
                lock = stack.enter_context(open(f"/run/lock/{name}.lock", "ab"))
                fcntl.flock(lock, flag | fcntl.LOCK_NB)
            yield

    def admit(self, requests):
        available = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                             if line.startswith("MemAvailable:"))) // 1024
        if len(os.sched_getaffinity(0)) < self.capacity * 8 or available < 32 * 1024:
            raise RuntimeError("Host CPU or RAM headroom changed")
        if any(request.vcpus == 32 for request in requests):
            if len(requests) != 1 or available < (64 + 24) * 1024:
                raise RuntimeError("The large QA VM requires an idle rig and 24 GiB host margin")
        inspect_capacity(WORKSPACE, requests)

    def available(self, slot, uuid):
        if self.worker.healthy(slot, uuid):
            return True
        gpu = self.device(slot)
        if self.defer_pearl and gpu.journal.exists() and PilotGPU.recover(
            gpu.journal, rig=self.worker.rig
        ).miner_stopped:
            gpu.preflight_miner(running=False)
            return True
        return False

    async def resume_pearl(self, slot, uuid):
        gpu = self.device(slot)
        if not self.defer_pearl or not gpu.journal.exists():
            return
        with self.own_gpu(gpu):
            previous = PilotGPU.recover(gpu.journal, rig=self.worker.rig)
            if (previous.bdf == gpu.bdf and previous.miner_stopped and self.clean(slot)
                    and await self.worker.api(uuid, "pearl-window") is True):
                await asyncio.to_thread(self.restore, previous, restart_pearl=True)

    @contextmanager
    def pci_transition(self):
        # PCI and CDI both depend on host-wide NVIDIA/DRM numbering.
        with open("/run/lock/pcg-ubuntu-pci-transition.lock", "ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def detach(self, gpu):
        parked = self.defer_pearl and gpu.miner_stopped and subprocess.check_output(
            ["docker", "inspect", "-f", "{{.State.Running}}", gpu.miner], text=True, timeout=8,
        ).strip() == "false"
        with self.pci_transition():
            gpu.preflight_miner(running=not parked)
            subprocess.run(["modprobe", "vfio-pci"], check=True, timeout=10)
            gpu.detach(parked=parked)
        node = Path("/dev/vfio") / str(gpu.group)
        metadata = node.stat()
        gpu.node_mode = (metadata.st_uid, metadata.st_gid, stat.S_IMODE(metadata.st_mode))
        gpu.persist()
        os.chown(node, 0, self.gid)
        node.chmod(0o660)

    def restore(self, gpu, *, restart_pearl=False):
        if not gpu.miner_stopped and not gpu.detached:
            return
        node = Path("/dev/vfio") / str(gpu.group)
        if node.exists():
            used = subprocess.run(["fuser", "-s", str(node)], timeout=5).returncode
            if used != 1:
                raise RuntimeError("Cannot verify that the GPU was released")
            if gpu.node_mode:
                uid, gid, mode = gpu.node_mode
                os.chown(node, uid, gid)
                node.chmod(mode)

        def start_miner(bdf):
            subprocess.run(["python3", "-B", str(self.recovery_helper), "--rig", self.worker.rig, "--multi-vm", bdf],
                           check=True, timeout=65)

        start = gpu.miner_stopped and (restart_pearl or not self.defer_pearl)
        with self.pci_transition():
            gpu.restore(start_miner if start else None)
        if start and not self.defer_pearl:
            since = subprocess.check_output(
                ["docker", "inspect", "-f", "{{.State.StartedAt}}", gpu.miner], text=True, timeout=10,
            ).strip()
            for _ in range(40):
                logs = subprocess.run(["docker", "logs", "--since", since, "--tail", "3500", gpu.miner],
                                      capture_output=True, text=True, timeout=10, check=True)
                if any("event=submit.ack " in line and "accepted=true" in line
                       for line in (logs.stdout + logs.stderr).splitlines()):
                    return
                time.sleep(10)
            raise RuntimeError("Pearl restart did not yield an accepted share")

    def resources(self, session, gpu, app_id):
        game_base = immutable(LIBRARY / "library" / str(app_id) / BUILDS[app_id] / "base.qcow2")
        inspect_base(game_base)
        resources = UbuntuResources(WORKSPACE, self.bundle, {session: gpu}, self.uid, self.gid,
                                    game_base, egress=True)
        cache = (LIBRARY / "steam-client.current").resolve(strict=True)
        if cache.parent != LIBRARY or not re.fullmatch(r"steam-client-[0-9]{10}-r2\.img", cache.name):
            raise RuntimeError("Expected a published immutable Steam client")
        resources.steam_cache = immutable(cache)
        resources.relay_directory = self.sockets
        resources.pin_readonly_assets = True
        for image in (resources.steam_cache, game_base):
            if image.stat().st_dev != WORKSPACE.stat().st_dev or not image.stat().st_mode & 0o004:
                raise RuntimeError("Cannot pin a read-only asset into the VM filesystem")
        subprocess.run(["setpriv", "--reuid", str(self.uid), "--regid", str(self.gid),
                        "--clear-groups", "/usr/bin/test", "-r", str(self.golden)], check=True, timeout=6)
        return resources

    async def snapshot(self, gpu, session, runtime, parent):
        data = await asyncio.to_thread(
            guest_command, runtime, "/usr/sbin/runuser",
            ["-u", "gaming", "--", "/usr/bin/env", "HOME=/home/gaming", "/usr/bin/python3",
             "/run/browser-seed/gta-save-files.py", "snapshot"], 24,
        )
        snapshot = json.loads(data)
        if not isinstance(snapshot, dict):
            raise ValueError("Invalid private save snapshot")
        receipt = await self.worker.api(gpu.uuid, "commit-save", str(session), parent, snapshot=snapshot)
        return receipt["id"] if receipt["status"] == "COMMITTED" else parent

    async def launch(self, slot, uuid, identifier):
        session = UUID(str(identifier))
        sid = str(session)
        gpu = self.device(slot)
        if gpu.uuid != uuid:
            raise RuntimeError("Controller assignment changed")
        with self.own_gpu(gpu), TemporaryDirectory(prefix="seed.", dir=WORKSPACE) as temporary:
            if not await asyncio.to_thread(self.clean, slot):
                raise RuntimeError("Local recovery is pending")
            if gpu.journal.exists() and self.defer_pearl:
                gpu.miner_stopped = PilotGPU.recover(gpu.journal, rig=self.worker.rig).miner_stopped
            gpu.persist()
            token = None
            ready = False
            ready_attempted = False
            resources = None
            runtime = None
            app_id = None
            parent = ""
            try:
                machine = await self.worker.api(uuid, "machine", sid)
                app_id = machine.get("game_app_id")
                if (app_id not in BUILDS or machine.get("game_build") != BUILDS[app_id]
                        or machine.get("steam_import") or machine.get("expired_booking")):
                    raise RuntimeError("Assignment is not supported by the multi-VM launcher")
                resources = await asyncio.to_thread(self.resources, session, gpu, app_id)
                media = machine.get("qa_direct_media")
                if media is not None:
                    rig = self.worker.rig
                    target = QA_STREAM_TARGETS.get(rig)
                    if ((rig != "rig4" and not target)
                            or media["port"] != session_media_port(rig, slot)):
                        raise RuntimeError("Unexpected media assignment")
                    ingress = target[1] if target else "192.168.1.137"
                    resources.media = QaUdpIngress(IPv4Address(media["client"]),
                                                   IPv4Address(ingress), media["port"])
                experiment = machine.get("qa_experiment")
                hardware = "8x16"
                if experiment is not None:
                    legacy_matrix = self.worker.rig == "rig4" and slot == "41"
                    alternate = QA_STREAM_TARGETS.get(self.worker.rig)
                    network_matrix = (alternate is not None and slot == alternate[0]
                                      and experiment["hardware"] == "8x16")
                    native_matrix = (self.worker.rig == "rig2" and slot == "01"
                                     and experiment.get("local_native") is True and experiment["network"] is None
                                     and resources.media is None)
                    owner_large = (self.worker.rig == "rig2" and slot == "01" and app_id == 3240220
                                   and resources.media is not None
                                   and experiment["hardware"] == "32x64" and experiment["network"] is None)
                    if not (native_matrix or owner_large or (resources.media is not None and (legacy_matrix or network_matrix))):
                        raise RuntimeError("Experimental resources require the dedicated QA lease")
                    if experiment.get("gaming_placement") is True:
                        if self.worker.rig != "rig2" or slot != "01" or experiment["hardware"] != "8x16":
                            raise RuntimeError("Unexpected QA gaming placement")
                        resources.qa_gaming_placement = True
                    if native_matrix:
                        fixture = WORKSPACE / ".qa-stk-1.5.raw"
                        if fixture.is_file():
                            resources.qa_game_fixture = fixture
                    hardware = experiment["hardware"]
                    if hardware not in QA_VM_PROFILES:
                        raise RuntimeError("Invalid QA resource profile")
                    if experiment["network"] is not None:
                        resources.netem = QA_NETEM_PROFILES[experiment["network"]]
                image, parent = await self.worker.api(uuid, "seed", sid,
                                                      "multi-vm-webrtc" if media else "multi-vm")
                seed = Path(temporary) / "browser.iso"
                seed.write_bytes(image)
                del image
                if await self.worker.api(uuid, "state", sid) != "ALLOCATING" or self.worker.stop.is_set():
                    return
                request = self.request(slot, session, hardware)
                token = await asyncio.to_thread(
                    self.leases.reserve, request, admit=self.admit,
                )
                launcher = UbuntuWorker(self.leases, QemuLauncher(resources), hardware_pilot=True)
                await self.worker.api(uuid, "advance", sid, "STOPPING_MINER")
                await asyncio.to_thread(self.detach, gpu)
                for stage in ("PREPARING_GPU", "CREATING_VM", "BOOTING_VM"):
                    await self.worker.api(uuid, "advance", sid, stage)
                await asyncio.to_thread(launcher.start, request, seed=seed)
                runtime = resources.running[session]
                await self.worker.api(uuid, "advance", sid, "PREPARING_STREAM")
                await asyncio.to_thread(verify_boot_stream, runtime, gpu, request,
                                        relay_path=resources.relay_path(runtime, session), webrtc=bool(media))
                await asyncio.to_thread(probe_steam_network, runtime)
                try:
                    await asyncio.to_thread(verify_gaming_isolation, runtime)
                except RuntimeError:
                    logging.exception("Isolation check failed before READY for %s", sid)
                    raise
                ready_attempted = True
                await self.worker.api(uuid, "webrtc-ready" if media else "websocket-ready", sid)
                ready = True
                await self.worker.api(uuid, "advertise", "off", "multi-vm")
                last_contact = time.monotonic()
                next_isolation_check = last_contact + 10
                next_save = last_contact + 180
                while not self.worker.stop.is_set() and runtime.process.poll() is None:
                    try:
                        state = await self.worker.api(uuid, "state", sid)
                        await self.worker.api(uuid, "advertise", "off", "multi-vm")
                        last_contact = time.monotonic()
                        if state in STOPPED:
                            break
                        if last_contact >= next_isolation_check:
                            await asyncio.to_thread(verify_gaming_isolation, runtime)
                            next_isolation_check = last_contact + 10
                        if app_id == 3240220 and last_contact >= next_save:
                            try:
                                parent = await self.snapshot(gpu, session, runtime, parent)
                            except (OSError, ValueError, RuntimeError, KeyError):
                                logging.warning("Save checkpoint will be retried for %s", sid)
                                next_save = last_contact + 15
                            else:
                                next_save = last_contact + 180
                    except OSError:
                        if time.monotonic() - last_contact >= 120:
                            break
                    await asyncio.sleep(2)
            finally:
                try:
                    await self.worker.api(uuid, "stop", sid)
                except OSError:
                    logging.warning("Controller unreachable during local shutdown of %s", sid)
                if token is not None:
                    if runtime is not None and ready_attempted and app_id == 3240220:
                        try:
                            await self.snapshot(gpu, session, runtime, parent)
                        except (OSError, ValueError, RuntimeError, KeyError):
                            logging.error("Keeping only the last synchronized save for %s", sid)
                    if resources is not None and session in resources.running:
                        stopped = await asyncio.to_thread(launcher.stop, session, token)
                        if not stopped:
                            raise RuntimeError("Owned QEMU process did not stop")
                    else:
                        self.leases.begin_cleanup(session, token)
                    directory = WORKSPACE / sid
                    if os.path.lexists(directory):
                        if directory.is_symlink() or directory.stat().st_uid != 0:
                            raise RuntimeError("Refusing to remove an unverified session workspace")
                        shutil.rmtree(directory)
                    if os.path.lexists(directory):
                        raise RuntimeError("Private workspace was not removed")
                    self.leases.acknowledge_cleanup(session, token)
                self.record_settlement(slot, sid, "COMPLETED" if ready else "FAILED")
                await asyncio.to_thread(self.restore, gpu)
                await self.settle_pending(slot, uuid)
