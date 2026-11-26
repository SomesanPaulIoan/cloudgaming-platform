"""Boot two disposable Ubuntu guests on Rig 4 without claiming any PCI device."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import time


BASE = Path("/var/lib/pcg-rig-worker/template/golden.qcow2")
FIRMWARE = Path("/usr/share/OVMF")


def agent(path, command, arguments=None):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(str(path))
        with sock.makefile("rwb") as wire:
            wire.write(json.dumps({"execute": command, "arguments": arguments or {}}).encode() + b"\n")
            wire.flush()
            reply = json.loads(wire.readline())
            if "error" in reply:
                raise RuntimeError(reply["error"])
            return reply.get("return")


def wait_guest(directory, process, started):
    deadline = started + 280
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{directory.name} QEMU exited early; see qemu.log")
        try:
            info = agent(directory / "agent.sock", "guest-get-osinfo")
            if info.get("id") != "ubuntu":
                raise RuntimeError(f"Unexpected guest OS: {info}")
            print(f"{directory.name}: Ubuntu {info.get('version-id')} agent ready "
                  f"in {time.monotonic() - started:.1f}s, QEMU PID {process.pid}", flush=True)
            return
        except (OSError, ValueError):
            time.sleep(2)
    raise TimeoutError(f"{directory.name}: Ubuntu agent did not respond")


def shutdown(directory, process):
    if process.poll() is not None:
        return
    started = time.monotonic()
    try:
        agent(directory / "agent.sock", "guest-shutdown", {"mode": "powerdown"})
    except (OSError, ValueError, RuntimeError):
        # A successful guest-shutdown can disconnect without sending a reply.
        pass
    try:
        process.wait(timeout=35)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        raise RuntimeError(f"{directory.name}: controlled shutdown timed out")
    print(f"{directory.name}: QEMU exited in {time.monotonic() - started:.1f}s", flush=True)


def main():
    if os.uname().nodename.split(".")[0] != "paul-ioan-somesan-rig-ai-4" or os.geteuid() == 0:
        raise SystemExit("Use the unprivileged Rig 4 operator account")
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise SystemExit("KVM access required")
    if BASE.stat().st_mode & 0o222:
        raise SystemExit("Golden image must be read-only")
    if shutil.disk_usage(Path.home()).free < 80 * 1024**3:
        raise SystemExit("Insufficient room for two diagnostic overlays")
    os.umask(0o077)
    processes = []
    with TemporaryDirectory(prefix="pcg-u4-", dir="/var/tmp") as temp:
        logs = Path.home() / ("evidence-" + Path(temp).name)
        logs.mkdir(mode=0o700)
        print(f"Evidence: {logs}", flush=True)
        try:
            for name in ("A", "B"):
                directory = Path(temp) / name
                directory.mkdir()
                disk = directory / "system.qcow2"
                subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
                                "-b", str(BASE), str(disk)], check=True, timeout=20)
                vars_path = directory / "vars.fd"
                shutil.copyfile(FIRMWARE / "OVMF_VARS_4M.fd", vars_path)
                argv = [
                    "nice", "-n", "15", "qemu-system-x86_64", "-name", f"pcg-ubuntu-diagnostic-{name}",
                    "-machine", "q35,accel=kvm", "-cpu", "host", "-smp", "4", "-m", "8192",
                    "-drive", f"if=pflash,format=raw,readonly=on,file={FIRMWARE / 'OVMF_CODE_4M.fd'}",
                    "-drive", f"if=pflash,format=raw,file={vars_path}",
                    "-drive", f"if=virtio,format=qcow2,file={disk}", "-nic", "none",
                    "-display", "none", "-serial", f"file:{logs / (name + '-serial.log')}",
                    "-device", "virtio-serial-pci",
                    "-chardev", f"socket,id=agent,path={directory / 'agent.sock'},server=on,wait=off",
                    "-device", "virtserialport,chardev=agent,name=org.qemu.guest_agent.0",
                ]
                with (logs / f"{name}-qemu.log").open("wb") as output:
                    started = time.monotonic()
                    process = subprocess.Popen(argv, stdout=output, stderr=subprocess.STDOUT)
                    processes.append((directory, process, started))
            with ThreadPoolExecutor(max_workers=2) as executor:
                for future in [executor.submit(wait_guest, *item) for item in processes]:
                    future.result()
            shutdown(*processes[0][:2])
            directory, process, _ = processes[1]
            if process.poll() is not None:
                raise RuntimeError("VM B stopped with VM A")
            agent(directory / "agent.sock", "guest-ping")
            print("VM B still responds after VM A shutdown", flush=True)
        finally:
            failures = []
            for directory, process, _ in processes:
                try:
                    shutdown(directory, process)
                except (RuntimeError, subprocess.TimeoutExpired) as exc:
                    failures.append(str(exc))
            if failures:
                raise RuntimeError("; ".join(failures))


if __name__ == "__main__":
    main()
