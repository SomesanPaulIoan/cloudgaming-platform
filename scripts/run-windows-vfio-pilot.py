"""Run a Rig 2 Windows pilot under its production hardware locks."""
from contextlib import ExitStack, contextmanager
import fcntl
import grp
import hashlib
import os
from pathlib import Path
import pwd
import re
import signal
import socket
import stat
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from staging_vfio import PilotGPU
from staging_topology import RIG_SLOTS

class StopRequested(Exception):
    pass


@contextmanager
def lock(name, mode):
    with open(f"/run/lock/{name}.lock", "ab") as descriptor:
        fcntl.flock(descriptor, mode)
        yield


def interrupted(_signum, _frame):
    raise StopRequested


def miner_running(gpu):
    state = subprocess.check_output(["docker", "inspect", "-f", "{{.State.Running}}", gpu.miner],
                                    text=True, timeout=10).strip()
    if state not in ("true", "false"):
        raise RuntimeError("Unexpected dedicated slot miner state")
    return state == "true"


def restore(gpu, node, *, restore_mining=True):
    with lock("pcg-ubuntu-pci-transition", fcntl.LOCK_EX):
        if node.exists():
            if subprocess.run(["fuser", "-s", str(node)], timeout=8).returncode != 1:
                raise RuntimeError("VFIO group still in use")
            if gpu.node_mode:
                uid, gid, mode = gpu.node_mode
                os.chown(node, uid, gid)
                node.chmod(mode)
        restart = lambda bdf: subprocess.run([
            "/usr/bin/python3", "-B", str(ROOT / "scripts/rig4-repair-pearl-cdi.py"),
            "--rig", "rig2", "--multi-vm", bdf,
        ], check=True, timeout=90, env={**os.environ, "PYTHONPATH": str(ROOT)})
        gpu.restore(restart if restore_mining else None)
        for attempt in range(20):
            try:
                gpu.preflight_miner(running=restore_mining)
                break
            except RuntimeError:
                if attempt == 19:
                    raise
                time.sleep(1)
        gpu.journal.unlink(missing_ok=True)


def main():
    if os.geteuid() or socket.gethostname().split(".")[0] != "paul-ioan-somesan-rig-ai-2":
        raise RuntimeError("Run on Rig 2 as root")
    owner = pwd.getpwuid(ROOT.stat().st_uid).pw_name
    argv = sys.argv[1:]
    slot = "01"
    if argv[:1] == ["--gpu-slot"] and len(argv) >= 3:
        slot, argv = argv[1], argv[2:]
    bdf = f"0000:{slot}:00.0"
    selected = RIG_SLOTS["rig2"].get(bdf)
    if not selected or selected.quarantine_reason:
        raise RuntimeError("Expected a healthy Rig 2 QA slot")
    journal = Path(f"/run/pcg-v2-windows-slot-{slot}/vfio.json")
    client_build = None
    if len(argv) == 2 and argv[0] == "--client-build":
        client_build = Path(argv[1]).resolve(strict=True)
        if (not re.fullmatch(r"/var/tmp/wcg\.[A-Za-z0-9]{8}/client", str(client_build))
                or client_build.stat().st_uid != ROOT.stat().st_uid or client_build.stat().st_mode & 0o077):
            raise RuntimeError("Unexpected private Windows client builder")
    elif argv not in ([], ["--restore"], ["--release"]) or (slot != "01" and not argv):
        raise RuntimeError("Unknown pilot operation")
    control = ["sudo", "-n", "-u", owner, str(ROOT.parent / "private-cloud-gaming/.venv/bin/python"),
               str(ROOT / "scripts/windows-slot-hold.py"), "--gpu-slot", slot]
    # The owner checks the actual database token using peer authentication.
    subprocess.run([*control, "verify"], check=True, timeout=10)
    with ExitStack() as locks:
        for name, mode in (("private-cloud-gaming-network", fcntl.LOCK_SH),
                           (f"pcg-staging-vfio-{selected.group}", fcntl.LOCK_EX),
                           (f"private-cloud-gaming-{slot}", fcntl.LOCK_EX)):
            locks.enter_context(lock(name, mode | fcntl.LOCK_NB))
        recovering = argv == ["--restore"]
        releasing = argv == ["--release"]
        if (recovering and not journal.exists()) or (releasing and journal.exists()):
            raise RuntimeError("Unexpected recovery journal state")
        journal.parent.mkdir(mode=0o700, exist_ok=True)
        if journal.exists():
            previous = PilotGPU.recover(journal, rig="rig2")
            if previous.bdf != bdf:
                raise RuntimeError("Recovery journal selects a different GPU")
            restore(previous, Path(f"/dev/vfio/{previous.group}"), restore_mining=recovering or miner_running(previous))
            if recovering:
                return
        gpu = PilotGPU(bdf, journal, "rig2")
        node = Path(f"/dev/vfio/{gpu.group}")
        if releasing:
            gpu.preflight_miner()
            if node.exists():
                raise RuntimeError("VFIO group is still available to a guest")
            visible = subprocess.check_output(["docker", "exec", gpu.miner, "nvidia-smi",
                "--query-gpu=uuid", "--format=csv,noheader"], text=True, timeout=10).strip()
            if visible != gpu.uuid:
                raise RuntimeError("Miner cannot identify the restored GPU")
            since = subprocess.check_output(["docker", "inspect", "-f", "{{.State.StartedAt}}", gpu.miner],
                                            text=True, timeout=10).strip()
            logs = subprocess.run(["docker", "logs", "--since", since, "--tail", "3500", gpu.miner],
                                  text=True, capture_output=True, check=True, timeout=10)
            if not any("event=submit.ack " in line and "accepted=true" in line
                       for line in (logs.stdout + logs.stderr).splitlines()):
                raise RuntimeError("Pool has not acknowledged a share since the miner restart")
            subprocess.run([*control, "release"], check=True, timeout=10)
            return
        media = ROOT / "runtime/windows-media"
        windows_media = Path(os.environ.get(
            "PCG_WINDOWS_MEDIA", media / "enterprise-ltsc.iso")).resolve(strict=True)
        windows_hash = os.environ.get("PCG_WINDOWS_MEDIA_SHA256", "").strip()
        if windows_hash and not re.fullmatch(r"[0-9a-fA-F]{64}", windows_hash):
            raise RuntimeError("Invalid Windows media SHA-256")
        builder = Path(os.environ.get(
            "PCG_WINDOWS_BUILDER", ROOT / "runtime/windows-installer")).resolve(strict=True)
        virtio = media / "virtio-win.iso"
        virtio_hash = "303f7ae40dad495d6ae474fdc571df58958a4dbc5c37a522d80f9a203867949d"
        if client_build and (client_build / "review.iso").exists():
            virtio = client_build / "review.iso"
            metadata = virtio.lstat()
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != ROOT.stat().st_uid:
                raise RuntimeError("Unexpected private Windows review media")
            with virtio.open("rb") as source:
                virtio_hash = hashlib.file_digest(source, "sha256").hexdigest()
        command = ["sudo", "-n", "-u", owner, "/usr/bin/python3",
                   str(ROOT / "scripts/boot-windows-qa-installer.py"),
                   str(client_build or builder), str(windows_media),
                   str(virtio), virtio_hash,
                   str(ROOT / "runtime/tpm-root"), "--resume", "--guest-devices"]
        if os.environ.get("PCG_WINDOWS_QA_EGRESS", "1") == "1":
            command.append("--qa-egress")
        if windows_hash:
            command += ["--windows-sha256", windows_hash]
        answer = os.environ.get("PCG_WINDOWS_ANSWER_IMAGE")
        if answer:
            command += ["--answer-image", answer]
        command.extend(["--vfio-bdf", bdf] if client_build else ["--vfio-slot-01"])
        if os.environ.get("PCG_WINDOWS_QA_HYPERV_CLOCK") == "1":
            command.append("--hyperv-clock")
        if client_build:
            command.append("--client-build")
            library = client_build / "shared-games.qcow2"
            if library.exists():
                metadata = library.lstat()
                if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0
                        or metadata.st_mode & 0o222):
                    raise RuntimeError("Unexpected shared Windows QA library")
                command.extend(["--readonly-library", str(library)])
        vm = None
        restore_mining = miner_running(gpu)
        try:
            with lock("pcg-ubuntu-pci-transition", fcntl.LOCK_EX):
                gpu.preflight_miner(running=restore_mining)
                subprocess.run(["modprobe", "vfio-pci"], check=True, timeout=10)
                gpu.detach(parked=not restore_mining)
                entry = node.stat()
                gpu.node_mode = (entry.st_uid, entry.st_gid, stat.S_IMODE(entry.st_mode))
                gpu.persist()
                os.chown(node, 0, grp.getgrnam("kvm").gr_gid)
                node.chmod(0o660)
            vm = subprocess.Popen(command, start_new_session=True)
            if vm.wait():
                raise RuntimeError("Windows pilot exited unsuccessfully")
        except StopRequested:
            pass
        finally:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            if vm and vm.poll() is None:
                vm.terminate()
                vm.wait(timeout=90)
            if journal.exists():
                restore(gpu, node, restore_mining=restore_mining)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    main()
