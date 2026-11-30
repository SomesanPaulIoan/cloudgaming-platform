"""Outbound-only worker for one browser gaming VM per remote rig."""
import asyncio
import json
import logging
from pathlib import Path
import os
import re
import shutil
import signal
import stat
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.request import Request, urlopen
from uuid import UUID

RUNTIME = Path("/var/lib/pcg-rig-worker")
CONTROLLER = "https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net"
STAGES = {
    "PCG_PILOT_MINER_STOPPING": "STOPPING_MINER",
    "PCG_PILOT_GPU_PREPARING": "PREPARING_GPU",
    "PCG_PILOT_VM_CREATING": "CREATING_VM",
    "PCG_PILOT_VM_BOOTING": "BOOTING_VM",
    "PCG_PILOT_STREAM_PREPARING": "PREPARING_STREAM",
}
BUILDS = {3240220: "25971420", 271590: "24129523"}


class Worker:
    def __init__(self):
        hostname = os.uname().nodename.split(".")[0]
        match = re.fullmatch(r"paul-ioan-somesan-rig-ai-([1234])", hostname)
        if not match or os.geteuid() != 0:
            raise RuntimeError("Expected a privileged CloudGaming rig worker")
        self.rig = "rig" + match[1]
        self.operator = hostname
        config_path = Path("/etc/pcg-rig-worker.json")
        if config_path.is_symlink() or config_path.stat().st_uid != 0 or config_path.stat().st_mode & 0o077:
            raise RuntimeError("Root-owned private worker configuration required")
        config = json.loads(config_path.read_text())
        self.token = config["token"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", self.token):
            raise ValueError("Invalid worker credential")
        self.devices = config["slots"]
        self.enabled_slots = set(config.get("enabled_slots", self.devices))
        if not self.enabled_slots <= self.devices.keys():
            raise ValueError("Unknown GPU in admission allowlist")
        self.allow_boot_gpu = self.rig == "rig1" and config.get("allow_boot_gpu") is True
        slots = {"17", "b3", "b4"} if self.rig == "rig1" else {"01", "41", "42", "81", "c1"}
        if self.rig == "rig2":
            if config.get("multi_vm") is not True:
                raise ValueError("Rig 2 uses this worker only in multi-VM mode")
            slots = {"01", "81", "82", "c1", "c2"}
        if self.allow_boot_gpu:
            slots.add("65")
        for slot, gpu in self.devices.items():
            if slot not in slots or not re.fullmatch(r"GPU-[0-9a-f-]{36}", gpu):
                raise ValueError("Invalid GPU binding")
        self.stop = asyncio.Event()
        self.multi_vm = None
        if config.get("multi_vm") is True:
            from ubuntu_multi_vm_worker import OnDemandUbuntu
            self.multi_vm = OnDemandUbuntu(self, Path(__file__).resolve().parent, golden=config.get("multi_vm_golden"),
                                          defer_pearl=config.get("multi_vm_defer_pearl") is True)


    def request(self, gpu, action, args, snapshot=None, windows=None):
        payload = {"gpu": gpu, "action": action, "args": args}
        if snapshot is not None:
            payload["snapshot"] = snapshot
        if windows is not None:
            payload["windows"] = windows
        req = Request(f"{CONTROLLER}/internal/rig-worker/{self.rig}", method="POST",
                      headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
                      data=json.dumps(payload).encode())
        with urlopen(req, timeout=4 if windows is not None else 18) as response:
            if action == "seed":
                image = response.read(100 * 1024**2 + 1)
                if len(image) > 100 * 1024**2 or image[32769:32774] != b"CD001":
                    raise ValueError("Unexpected guest seed")
                return image, response.headers.get("X-PCG-Save-Parent", "")
            return json.loads(response.read())

    def windows_media(self, gpu, session, **payload):
        return self.request(gpu, "windows-media", [str(session)], windows=payload)

    async def api(self, gpu, action, *args, snapshot=None):
        return await asyncio.to_thread(self.request, gpu, action, args, snapshot)

    def healthy(self, slot, gpu):
        device = Path(f"/sys/bus/pci/devices/0000:{slot}:00.0")
        expected_boot = "1" if self.allow_boot_gpu and slot == "65" else "0"
        if (device / "driver").resolve().name != "nvidia" or (device / "boot_vga").read_text().strip() != expected_boot:
            return False
        identity = subprocess.check_output(
            ["nvidia-smi", "-i", gpu, "--query-gpu=uuid,pci.bus_id", "--format=csv,noheader"], text=True, timeout=8)
        if identity.strip().lower() != f"{gpu}, 00000000:{slot}:00.0".lower():
            return False
        return subprocess.check_output(
            ["docker", "inspect", "-f", "{{.State.Running}}", f"pearl-gpu-{slot}"], text=True, timeout=8,
        ).strip() == "true"

    async def launch(self, slot, gpu, identifier):
        session = str(UUID(str(identifier)))
        vm = None
        started = False
        recovered = False
        ready = False
        with TemporaryDirectory(prefix="session.", dir=RUNTIME / "sessions") as directory:
            stage = Path(directory)
            try:
                machine = await self.api(gpu, "machine", session)
                app = machine.get("game_app_id")
                build = BUILDS.get(app)
                if not build or build != machine.get("game_build"):
                    raise RuntimeError("Assigned GTA build unavailable")
                for name in ("verify-remote-pci.sh", "rig3-ice-tap-policy.sh", "rig3-steam-egress.sh",
                             "steam-egress.json", "stream_relay.py", "golden.qcow2"):
                    os.link(RUNTIME / "template" / name, stage / name)
                for directory_name in ("scripts", "python-deps"):
                    shutil.copytree(RUNTIME / "template" / directory_name, stage / directory_name,
                                    copy_function=os.link)
                (stage / "stream-session").write_text(session + "\n")
                (stage / "game-build").write_text(f"{app} {build}\n")
                if machine.get("steam_import") is True:
                    account = machine["account_id"]
                    if self.rig != "rig3" or app != 271590 or type(account) is not int or account < 1:
                        raise ValueError("Invalid Steam import assignment")
                    disk = RUNTIME / "import-disks" / f"account-{account}.raw"
                    metadata = disk.lstat()
                    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0
                            or stat.S_IMODE(metadata.st_mode) != 0o600
                            or metadata.st_size != 700000000000):
                        raise ValueError("Steam import disk unavailable")
                    os.link(disk, stage / "steam-import.raw")
                image, save_parent = await self.api(gpu, "seed", session)
                (stage / "browser.iso").write_bytes(image)
                del image
                if await self.api(gpu, "state", session) != "ALLOCATING" or self.stop.is_set():
                    return

                boot_args = ("--approved-boot-gpu",) if self.allow_boot_gpu and slot == "65" else ()
                vm = await asyncio.create_subprocess_exec(
                    "bash", str(stage / "verify-remote-pci.sh"), slot, str(stage), "browser",
                    "--webrtc-internet-probe", *boot_args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                )

                async def monitor():
                    last = time.monotonic()
                    while vm.returncode is None:
                        if self.stop.is_set() or time.monotonic() - last >= 300:
                            break
                        try:
                            state = await self.api(gpu, "state", session)
                            last = time.monotonic()
                            if state in {"STOPPING", "CLEANING", "FAILED", "COMPLETED"}:
                                break
                        except OSError:
                            pass
                        await asyncio.sleep(3)
                    (stage / "stop-webrtc-pilot").touch()

                guard = asyncio.create_task(monitor())
                try:
                    async for raw in vm.stdout:
                        line = raw.decode(errors="replace").strip()
                        logging.info("%s", line)
                        started |= line == "PCG_PILOT_MINER_STOPPING"
                        recovered |= line == f"Fresh accepted share from pearl-gpu-{slot}."
                        if line in STAGES and await self.api(gpu, "state", session) != "STOPPING":
                            await self.api(gpu, "advance", session, STAGES[line])
                        if line == "GATEWAY_PROBE_READY" and await self.api(gpu, "state", session) == "PREPARING_STREAM":
                            await self.api(gpu, "webrtc-ready", session)
                            ready = True
                        if line == "PCG_SAVE_CHECKPOINT":
                            snapshot = json.loads((stage / "save-checkpoint.json").read_text())
                            try:
                                receipt = await self.api(gpu, "commit-save", session, save_parent,
                                                         snapshot=snapshot)
                                if receipt["status"] == "COMMITTED":
                                    save_parent = receipt["id"]
                            except OSError:
                                logging.warning("Vault upload pending; private overlay retained")
                        if line == "PCG_PILOT_TEARDOWN":
                            await self.api(gpu, "stop", session)
                finally:
                    (stage / "stop-webrtc-pilot").touch()
                    async for raw in vm.stdout:
                        recovered |= raw.decode(errors="replace").strip() == f"Fresh accepted share from pearl-gpu-{slot}."
                    await vm.wait()
                    guard.cancel()
                    await asyncio.gather(guard, return_exceptions=True)
            finally:
                await self.api(gpu, "stop", session)
                if (not started or recovered) and await asyncio.to_thread(self.healthy, slot, gpu):
                    await self.api(gpu, "finalize", session,
                                   "COMPLETED" if ready and vm.returncode == 0 else "FAILED")
                else:
                    self.devices.pop(slot, None)
                    logging.error("GPU %s quarantined after unconfirmed recovery", slot)

    def library_ready(self):
        if self.rig != "rig1":
            return True
        library = Path("/var/lib/libvirt/images/gaming-pilot/library")
        for app, build in BUILDS.items():
            directory = library / str(app) / build
            for name in ("base.qcow2", "sha256"):
                candidate = directory / name
                try:
                    metadata = candidate.lstat()
                except FileNotFoundError:
                    return False
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or stat.S_IMODE(metadata.st_mode) != 0o444:
                    return False
        return True

    async def serve_device(self, slot, gpu):
        while not self.stop.is_set():
            try:
                await self.multi_vm.settle_pending(slot, gpu)
                available = (slot in self.enabled_slots and self.library_ready()
                             and await asyncio.to_thread(self.multi_vm.clean, slot)
                             and await asyncio.to_thread(self.multi_vm.available, slot, gpu))
                await self.api(gpu, "advertise", "on" if available else "off", "multi-vm")
                if available and not self.stop.is_set():
                    claim = await self.api(gpu, "claim", "multi-vm")
                    if claim:
                        await self.multi_vm.launch(slot, gpu, claim["id"])
                    else:
                        await self.multi_vm.resume_pearl(slot, gpu)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                logging.exception("Multi-VM operation failed on %s", slot)
                try:
                    await self.api(gpu, "advertise", "off", "multi-vm")
                except OSError:
                    logging.warning("Worker advertisement will expire")
            await asyncio.sleep(2)

    async def serve(self):
        loop = asyncio.get_running_loop()
        for name in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(name, self.stop.set)
        try:
            if self.multi_vm is not None:
                await asyncio.gather(*(self.serve_device(slot, gpu) for slot, gpu in self.devices.items()))
                return
            while not self.stop.is_set():
                library_ready = self.library_ready()
                for slot, gpu in list(self.devices.items()):
                    try:
                        available = library_ready and slot in self.enabled_slots and await asyncio.to_thread(self.healthy, slot, gpu)
                        await self.api(gpu, "advertise", "on" if available else "off")
                        claim = await self.api(gpu, "claim") if available else None
                        if claim:
                            await self.launch(slot, gpu, claim["id"])
                            break
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                        logging.exception("Worker operation failed on %s", slot)
                await asyncio.sleep(2)
        finally:
            for gpu in self.devices.values():
                try:
                    await self.api(gpu, "advertise", "off")
                except OSError:
                    logging.warning("Worker advertisement will expire")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(Worker().serve())
