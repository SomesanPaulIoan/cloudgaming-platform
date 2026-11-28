"""Run the Rig 2 slot 01 Windows pilot under the production hardware locks."""
from contextlib import ExitStack, contextmanager
import fcntl
import grp
import os
from pathlib import Path
import pwd
import signal
import socket
import stat
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from staging_vfio import PilotGPU

BDF = "0000:01:00.0"
JOURNAL = Path("/run/pcg-v2-windows-slot-01/vfio.json")


class StopRequested(Exception):
    pass


@contextmanager
def lock(name, mode):
    with open(f"/run/lock/{name}.lock", "ab") as descriptor:
        fcntl.flock(descriptor, mode)
        yield


def interrupted(_signum, _frame):
    raise StopRequested


def restore(gpu, node):
    with lock("pcg-ubuntu-pci-transition", fcntl.LOCK_EX):
        if node.exists():
            if subprocess.run(["fuser", "-s", str(node)], timeout=8).returncode != 1:
                raise RuntimeError("VFIO group still in use")
            if gpu.node_mode:
                uid, gid, mode = gpu.node_mode
                os.chown(node, uid, gid)
                node.chmod(mode)
        gpu.restore(lambda bdf: subprocess.run([
            "/usr/bin/python3", "-B", str(ROOT / "scripts/rig4-repair-pearl-cdi.py"),
            "--rig", "rig2", "--multi-vm", bdf,
        ], check=True, timeout=90, env={**os.environ, "PYTHONPATH": str(ROOT)}))
        for attempt in range(20):
            try:
                gpu.preflight_miner()
                break
            except RuntimeError:
                if attempt == 19:
                    raise
                time.sleep(1)
        JOURNAL.unlink(missing_ok=True)


def main():
    if os.geteuid() or socket.gethostname().split(".")[0] != "paul-ioan-somesan-rig-ai-2":
        raise RuntimeError("Run on Rig 2 as root")
    owner = pwd.getpwuid(ROOT.stat().st_uid).pw_name
    if sys.argv[1:] not in ([], ["--restore"], ["--release"]):
        raise RuntimeError("Unknown pilot operation")
    control = ["sudo", "-n", "-u", owner, str(ROOT.parent / "private-cloud-gaming/.venv/bin/python"),
               str(ROOT / "scripts/windows-slot-hold.py")]
    # The owner checks the actual database token using peer authentication.
    subprocess.run([*control, "verify"], check=True, timeout=10)
    with ExitStack() as locks:
        for name, mode in (("private-cloud-gaming-network", fcntl.LOCK_SH),
                           ("pcg-staging-vfio-49", fcntl.LOCK_EX),
                           ("private-cloud-gaming-01", fcntl.LOCK_EX)):
            locks.enter_context(lock(name, mode | fcntl.LOCK_NB))
        recovering = sys.argv[1:] == ["--restore"]
        releasing = sys.argv[1:] == ["--release"]
        if (recovering and not JOURNAL.exists()) or (releasing and JOURNAL.exists()):
            raise RuntimeError("Unexpected recovery journal state")
        JOURNAL.parent.mkdir(mode=0o700, exist_ok=True)
        if JOURNAL.exists():
            previous = PilotGPU.recover(JOURNAL, rig="rig2")
            restore(previous, Path(f"/dev/vfio/{previous.group}"))
            if recovering:
                return
        gpu = PilotGPU(BDF, JOURNAL, "rig2")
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
        command = ["sudo", "-n", "-u", owner, "/usr/bin/python3",
                   str(ROOT / "scripts/boot-windows-qa-installer.py"),
                   str(ROOT / "runtime/windows-installer"), str(media / "enterprise-ltsc.iso"),
                   str(media / "virtio-win.iso"),
                   "303f7ae40dad495d6ae474fdc571df58958a4dbc5c37a522d80f9a203867949d",
                   str(ROOT / "runtime/tpm-root"), "--resume", "--qa-egress", "--guest-devices", "--vfio-slot-01"]
        if os.environ.get("PCG_WINDOWS_QA_HYPERV_CLOCK") == "1":
            command.append("--hyperv-clock")
        vm = None
        try:
            with lock("pcg-ubuntu-pci-transition", fcntl.LOCK_EX):
                gpu.preflight_miner()
                subprocess.run(["modprobe", "vfio-pci"], check=True, timeout=10)
                gpu.detach()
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
            if JOURNAL.exists():
                restore(gpu, node)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    main()
