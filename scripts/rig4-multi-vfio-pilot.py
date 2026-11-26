"""Isolated GPU staging trial. Run from an inspected private bundle."""
import argparse
import asyncio
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
import fcntl
import grp
from ipaddress import IPv4Network
import json
import os
from pathlib import Path
import pwd
import shutil
import signal
import stat
import subprocess
import time
from uuid import UUID

from multi_vm import Budget, Request, Slot
from multi_vm_leases import LocalLeases
from staging_fleet import StagingFleet
from staging_game import inspect_base
from windows_storage import AUXILIARY_BYTES, qcow_measure
from staging_network import IsolatedNetwork
from staging_qemu import QemuLauncher
from staging_ubuntu import UbuntuResources, pilot_egress, probe_steam_network, verify_boot_stream
from staging_vfio import PilotGPU
from staging_topology import RIG_SLOTS
from vm import Image, validate_backing
from windows_worker import UbuntuWorker

def check_host_capacity(requests, uid, gid):
    available_mib = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                             if line.startswith("MemAvailable:"))) // 1024
    required_mib = sum(request.ram_mib for request in requests) + 16 * 1024
    if available_mib < required_mib:
        raise RuntimeError(f"Insufficient host RAM: {available_mib} MiB available, {required_mib} MiB required")
    if len(os.sched_getaffinity(0)) < sum(request.vcpus for request in requests):
        raise RuntimeError("Host CPU affinity is too small for the pilot")
    probe = """
import fcntl, os
fd = os.open('/dev/kvm', os.O_RDWR)
if fcntl.ioctl(fd, 0xae00, 0) != 12:
    raise RuntimeError('Unexpected KVM API version')
os.close(fd)
fd = os.open('/dev/vhost-vsock', os.O_RDWR)
os.close(fd)
for name in ('OVMF_CODE_4M.fd', 'OVMF_VARS_4M.fd'):
    with open('/usr/share/OVMF/' + name, 'rb') as firmware:
        if not firmware.read(1):
            raise RuntimeError('Empty OVMF firmware')
"""
    subprocess.run(["setpriv", "--reuid", str(uid), "--regid", str(gid), "--clear-groups",
                    "--no-new-privs", "python3", "-c", probe], check=True, timeout=15)
    print(f"Staging host: {available_mib} MiB RAM available, {required_mib} MiB required", flush=True)


def check_idle(*, recovery_gpus=()):
    for service in ("pcg-rig-worker",):
        status = subprocess.run(["systemctl", "is-active", service], text=True,
                                capture_output=True, timeout=10)
        if status.stdout.strip() not in {"inactive", "failed", "unknown"}:
            raise RuntimeError(f"{service} is active or cannot be verified; no changes applied")
    if subprocess.run(["pgrep", "-x", "qemu-system-x86"], timeout=5).returncode != 1:
        raise RuntimeError("Rig 4 is not idle")
    assigned = {entry.name for entry in Path("/sys/bus/pci/drivers/vfio-pci").glob("0000:*")}
    allowed = {address for gpu in recovery_gpus for address, _ in gpu.devices()}
    if assigned - allowed:
        raise RuntimeError("An existing VFIO assignment must be reviewed first")


def launch_sessions(fleet, requests, seeds):
    launches = tuple(zip(requests, seeds, strict=True))

    async def start():
        results = await asyncio.gather(*(fleet.start(r, s) for r, s in launches),
                                       return_exceptions=True)
        failures = [str(r) for r in results if isinstance(r, BaseException)]
        if failures:
            raise RuntimeError("; ".join(failures))
        return results
    return asyncio.run(start())


def recovery_helper(bundle):
    helper = bundle / "rig4-repair-pearl-cdi.py"
    metadata = helper.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022:
        raise RuntimeError("Expected a root-owned, non-writable Pearl recovery helper")
    return helper


def restore_gpu(gpu, permissions, *, defer_miner=False):
    if not gpu.miner_stopped and not gpu.detached and not gpu.restore_persistence and not gpu.reset_methods:
        return
    started = time.monotonic()
    node = Path("/dev/vfio") / str(gpu.group)
    if node.exists():
        held = subprocess.run(["fuser", "-s", str(node)], timeout=5).returncode
        if held != 1:
            raise RuntimeError(f"Cannot confirm VFIO group {gpu.group} is unused")
        if gpu.group in permissions or gpu.node_mode is not None:
            uid, group, mode = permissions.get(gpu.group, gpu.node_mode)
            os.chown(node, uid, group)
            node.chmod(mode)
    if defer_miner:
        gpu.restore(None)
        return
    repair = recovery_helper(Path(__file__).resolve().parent)

    def restart_and_verify(bdf):
        subprocess.run(["/usr/bin/python3", "-B", str(repair), "--rig", gpu.rig, bdf],
                       check=True, timeout=70)
        since = subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.StartedAt}}", gpu.miner],
            text=True, timeout=10).strip()
        print(f"{bdf}: host driver and miner restored in {time.monotonic()-started:.1f}s", flush=True)
        for _ in range(40):
            logs = subprocess.run(["docker", "logs", "--since", since, "--tail", "3500", gpu.miner],
                                  capture_output=True, text=True, timeout=10, check=True)
            if any("event=submit.ack " in line and "accepted=true" in line
                   for line in (logs.stdout + logs.stderr).splitlines()):
                print(f"{bdf}: fresh accepted share observed in {time.monotonic()-started:.1f}s", flush=True)
                return
            time.sleep(10)
        raise RuntimeError(f"{bdf}: miner resumed; fresh accepted share not seen")

    # PilotGPU persists recovery completion only after this callback succeeds.
    gpu.restore(restart_and_verify)


def finish_miners(gpus, workspace):
    pending = [gpu for gpu in gpus if gpu.miner_stopped]
    if not pending:
        return
    for gpu in gpus:
        if (Path("/sys/bus/pci/devices") / gpu.bdf / "driver").resolve(strict=True).name != "nvidia":
            raise RuntimeError("Cannot regenerate CDI until both target GPUs return to NVIDIA")
    spec = Path("/run/cdi/nvidia.yaml")
    if not spec.exists():
        spec = Path("/etc/cdi/nvidia.yaml")
    if spec.exists():
        metadata = spec.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022:
            raise RuntimeError("Unexpected NVIDIA CDI spec ownership or permissions")
        backup = workspace / f"nvidia-cdi-before-{time.time_ns()}.yaml"
        shutil.copyfile(spec, backup)
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(prefix=".pcg-rig4-", dir=spec.parent) as directory:
            updated = Path(directory) / spec.name
            result = subprocess.run(["nvidia-ctk", "cdi", "generate", f"--output={updated}"],
                                    capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise RuntimeError(f"CDI generation failed: {result.stderr[-4096:]}")
            if any(gpu.uuid not in updated.read_text() for gpu in gpus):
                raise RuntimeError("Generated CDI is missing a pilot GPU")
            os.replace(updated, spec)
    with ThreadPoolExecutor(max_workers=len(pending)) as executor:
        results = [executor.submit(restore_gpu, gpu, {}) for gpu in pending]
        failures = [str(task.exception()) for task in results if task.exception()]
    if failures:
        raise RuntimeError("Manual miner recovery required: " + "; ".join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sessions", nargs="+", type=UUID)
    parser.add_argument("--rig", default="rig4", choices=RIG_SLOTS)
    parser.add_argument("--approved-boot-gpu", action="store_true")
    parser.add_argument("--disk-gib", type=int, choices=range(14, 65), default=64)
    parser.add_argument("--golden", type=Path, help="Root-owned read-only staging golden image")
    parser.add_argument("--gpu", action="append",
                        help="Select one authorized BDF per session, in order")
    parser.add_argument("--egress", action="store_true", help="Enable the approved Rig 4 Steam firewall pilot")
    parser.add_argument("--game", choices=("enhanced", "legacy"), help="Attach an immutable GTA build with private guest writes")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--recover", action="store_true", help="Recover an interrupted pilot after QEMU has stopped")
    mode.add_argument("--check-only", action="store_true",
                      help="Check admission and hardware prerequisites without starting the pilot")
    parser.add_argument("--hold-seconds", type=int, default=0,
                        help="Bounded window for the authenticated staging player")
    args = parser.parse_args()
    slots = RIG_SLOTS[args.rig]
    selected = args.gpu or (list(slots) if args.rig != "rig4" else ["0000:41:00.0", "0000:81:00.0"])
    if any(bdf not in slots for bdf in selected) or (args.rig != "rig4" and (args.egress or args.game)):
        parser.error("Unexpected GPU or unsupported game networking on this rig")
    if (not 2 <= len(selected) <= len(slots) or len(set(selected)) != len(selected)
            or len(selected) != len(args.sessions)):
        parser.error("Select two to five distinct GPUs with one session UUID each")
    if args.approved_boot_gpu and (args.rig != "rig1" or "0000:65:00.0" not in selected):
        parser.error("The approved boot GPU option applies only to Rig 1 BDF 65:00.0")
    if not 0 <= args.hold_seconds <= 900 or ((args.recover or args.check_only) and args.hold_seconds):
        parser.error("The staging player window must be between 0 and 900 seconds")
    hostname = "paul-ioan-somesan-rig-ai-" + args.rig[-1]
    if os.geteuid() or os.uname().nodename.split(".")[0] != hostname:
        parser.error("Run as root on the selected pilot rig")
    operator = pwd.getpwnam(hostname)
    gid = grp.getgrnam("kvm").gr_gid
    os.umask(0o027)
    bundle = Path(__file__).resolve().parent
    recovery_helper(bundle)
    run_id = str(args.sessions[0])
    workspace = Path("/var/tmp") / f"p{args.rig[-1]}-{args.sessions[0].hex[:12]}"
    legacy_workspace = Path("/var/tmp") / f"pcg-{args.rig}-pilot-{run_id}"
    if args.recover and not (workspace.exists() or workspace.is_symlink()):
        workspace = legacy_workspace
    if not args.recover:
        for sid in args.sessions:
            directory = workspace / str(sid)
            paths = (directory / f"{sid}.sock", directory / "qemu" / "agent.sock",
                     directory / "qemu" / "qmp.sock")
            if any(len(os.fsencode(path)) >= 108 for path in paths):
                raise RuntimeError("Pilot socket path exceeds the Linux AF_UNIX limit")
    suffix = "-egress" if args.egress else ""
    seeds = [bundle / f"{sid}{suffix}.iso" for sid in args.sessions]
    for seed in seeds:
        with seed.open("rb") as media:
            media.seek(32769)
            if media.read(5) != b"CD001":
                raise RuntimeError(f"Invalid seed: {seed.name}")
    if len(set(args.sessions)) != len(args.sessions):
        raise RuntimeError("Distinct session UUIDs required")
    gpus = [PilotGPU(bdf, rig=args.rig, approved_boot=args.approved_boot_gpu and bdf == "0000:65:00.0")
            for bdf in selected]
    requests = [
        Request(sid, Slot(gpu.bdf, 50000+i, IPv4Network(f"172.29.{240+i}.0/30"),
                          IPv4Network(f"172.31.{240+i}.0/30")), vcpus=8, storage_bytes=args.disk_gib*1024**3)
        for i, (sid, gpu) in enumerate(zip(args.sessions, gpus), 1)
    ]

    game_base = None
    golden = Path("/var/lib/pcg-rig-worker/template/golden.qcow2")
    if args.rig == "rig1" and not args.recover:
        golden = Path("/var/lib/pcg-rig-worker/staging-ubuntu-base.qcow2")
    if args.rig == "rig2":
        golden = Path("/var/lib/libvirt/images/gaming-pilot/staging-ubuntu-base.qcow2")
    if args.golden is not None:
        golden = args.golden.absolute()
    if args.game and not args.recover:
        app_id, build = {"enhanced": ("3240220", "25971420"), "legacy": ("271590", "24129523")}[args.game]
        game_base = Path("/var/lib/libvirt/images/gaming-pilot/library") / app_id / build / "base.qcow2"
        if game_base.stat().st_uid != 0:
            raise RuntimeError("The installed library must be owned by root")

    with ExitStack() as stack:
        # Exclude the legacy launcher while using its PCI targets. Internal
        # staging launch and cleanup operate under separate PCI/session locks.
        lock_names = ["pcg-remote-pci-check", *(f"pcg-staging-vfio-{gpu.group}" for gpu in gpus)]
        if args.rig == "rig2":
            lock_names.extend(["private-cloud-gaming-network",
                               *(f"private-cloud-gaming-{gpu.bdf[5:7]}" for gpu in gpus)])
        for name in lock_names:
            lock = stack.enter_context(open(f"/run/lock/{name}.lock", "ab"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_idle(recovery_gpus=gpus if args.recover else ())
        if args.recover:
            if workspace.is_symlink() or workspace.stat().st_uid != 0:
                raise RuntimeError("Expected the original root-owned workspace")
            recovering_gpus = []
            for request, selected in zip(requests, gpus):
                sid = request.session
                journal = workspace / f"gpu-{selected.group}.json"
                if journal.is_symlink() or journal.stat().st_uid != 0:
                    raise RuntimeError("Expected the original root-owned recovery journal")
                directory = workspace / str(sid)
                if directory.exists():
                    if directory.is_symlink() or directory.stat().st_uid != 0:
                        raise RuntimeError("Expected the original root-owned session workspace")
                    (directory / "verified-video.json").unlink(missing_ok=True)
                gpu = PilotGPU.recover(journal, rig=args.rig)
                if gpu.bdf != selected.bdf:
                    raise RuntimeError("Journal does not match the selected GPU")
                restore_gpu(gpu, {}, defer_miner=True)
                recovering_gpus.append(gpu)
                suffix = gpu.bdf.translate(str.maketrans("", "", ":."))
                network = IsolatedNetwork(sid, f"pm{suffix}", f"pe{suffix}")
                if gpu.egress_session:
                    if gpu.egress_session != sid:
                        raise RuntimeError("Egress journal does not match this session")
                    pilot_egress(sid, request.slot.egress).recover()
                if (Path("/run/netns") / network.namespace).exists():
                    if not gpu.egress_session:
                        network.verify()
                    else:
                        output = subprocess.check_output(
                            ["ip", "-n", network.namespace, "-j", "link", "show"], timeout=10)
                        allowed = {"lo", network.media_tap, network.egress_tap, "guestbr0"}
                        if {item["ifname"] for item in json.loads(output)} - allowed:
                            raise RuntimeError("Unexpected interface during namespace recovery")
                    network.cleanup()
                gpu.egress_session = None
                gpu.persist()
            finish_miners(recovering_gpus, workspace)
            return
        if workspace.exists() or workspace.is_symlink():
            raise RuntimeError("Pilot workspace already exists. Preserve its evidence, recover if needed, "
                               "and generate fresh session UUIDs and seeds for another run")
        for journal in (journal for pattern in (f"p{args.rig[-1]}-*", f"pcg-{args.rig}-pilot-*")
                        for journal in Path("/var/tmp").glob(f"{pattern}/gpu-*.json")):
            parent = journal.parent
            if journal.is_symlink() or parent.is_symlink() or parent.stat().st_uid != 0:
                continue
            prior = PilotGPU.recover(journal, rig=args.rig)
            if prior.miner_stopped or prior.detached or prior.egress_session or prior.restore_persistence or prior.reset_methods:
                raise RuntimeError(f"Unfinished GPU recovery at {journal}; refusing new pilot")
        if golden.is_symlink() or golden.stat().st_uid != 0:
            raise RuntimeError("Expected a root-owned golden image at the configured path")
        check_host_capacity(requests, operator.pw_uid, gid)
        subprocess.run(["setpriv", "--reuid", str(operator.pw_uid), "--regid", str(gid),
                        "--clear-groups", "/usr/bin/test", "-r", str(golden)], check=True, timeout=10)
        validate_backing(Image("ubuntu", "24.04", golden,
                               disk_bytes=min(request.storage_bytes for request in requests)))
        if game_base:
            inspect_base(game_base)
            subprocess.run(["setpriv", "--reuid", str(operator.pw_uid), "--regid", str(gid),
                            "--clear-groups", "/usr/bin/test", "-r", str(game_base)],
                           check=True, timeout=10)
        system_budget = sum(qcow_measure(request.storage_bytes) for request in requests)
        fs = shutil.disk_usage(workspace.parent)
        reserve = AUXILIARY_BYTES + fs.total // 5
        minimum_free = system_budget + reserve
        print(f"Staging storage: {fs.free} free bytes, {system_budget} system overlay bytes, "
              f"{reserve} host reserve bytes", flush=True)
        if fs.free < minimum_free:
            raise RuntimeError(f"Insufficient staging storage: {fs.free} free bytes, "
                               f"{minimum_free} required, {minimum_free - fs.free} additional bytes needed")
        for gpu in gpus:
            gpu.preflight_miner()
        if args.egress:
            for request in requests:
                pilot_egress(request.session, request.slot.egress).preflight()
            print("Both Steam egress policies passed host preflight", flush=True)
        if args.check_only:
            print("Pilot preflight passed; no VM started or GPU detached", flush=True)
            return
        subprocess.run(["modprobe", "vfio-pci"], check=True, timeout=15)
        workspace.mkdir(mode=0o750)
        os.chown(workspace, 0, gid)
        for gpu in gpus:
            gpu.journal = workspace / f"gpu-{gpu.group}.json"
            gpu.persist()
        print(f"Pilot evidence: {workspace}", flush=True)
        budget = Budget(sum(request.vcpus for request in requests),
                        sum(request.ram_mib for request in requests),
                        sum(request.storage_bytes for request in requests))
        store = LocalLeases(workspace / "leases.db", budget,
                            golden, workspace,
                            sysfs=Path("/sys/bus/pci/devices"), capacity=len(requests), ubuntu_pilot=True,
                            approved_boot_gpu="0000:65:00.0" if args.approved_boot_gpu else None)
        resources = UbuntuResources(workspace, bundle, dict(zip(args.sessions, gpus)), operator.pw_uid, gid, game_base, args.egress)
        worker = UbuntuWorker(store, QemuLauncher(resources), hardware_pilot=True)
        permissions = {}
        try:
            for gpu in gpus:
                gpu.preflight_miner()
                gpu.detach()
                node = Path("/dev/vfio") / str(gpu.group)
                metadata = node.stat()
                permissions[gpu.group] = (metadata.st_uid, metadata.st_gid, stat.S_IMODE(metadata.st_mode))
                gpu.node_mode = permissions[gpu.group]
                gpu.persist()
                os.chown(node, 0, gid)
                node.chmod(0o660)
            fleet = StagingFleet(worker, len(requests))
            tokens = launch_sessions(fleet, requests, seeds)
            with ThreadPoolExecutor(max_workers=len(requests)) as executor:
                probes = [executor.submit(verify_boot_stream, resources.running[request.session], gpu, request)
                          for request, gpu in zip(requests, gpus, strict=True)]
                evidence_by_session = [probe.result() for probe in probes]
            if args.egress:
                for sid in args.sessions:
                    print(f"{sid}: {probe_steam_network(resources.running[sid])}", flush=True)
            for sid, evidence in zip(args.sessions, evidence_by_session):
                runtime = resources.running[sid]
                pending = runtime.directory / "verified-video.tmp"
                pending.write_text(json.dumps({"session": str(sid), **evidence}))
                os.chown(pending, 0, gid)
                pending.replace(runtime.directory / "verified-video.json")
                print(f"{sid}: {evidence}", flush=True)
            stopped = set()
            if args.hold_seconds:
                print(f"Authenticated staging player window: {args.hold_seconds}s", flush=True)
                deadline = time.monotonic() + args.hold_seconds
                while len(stopped) < len(args.sessions) and time.monotonic() < deadline:
                    for sid, token, gpu in zip(args.sessions, tokens, gpus):
                        if sid in stopped:
                            continue
                        marker = resources.running[sid].sockets / "stop-requested"
                        try:
                            entry = marker.lstat()
                        except FileNotFoundError:
                            continue
                        if not stat.S_ISREG(entry.st_mode) or entry.st_uid != operator.pw_uid:
                            raise RuntimeError("Unexpected ownership of QA stop request")
                        if not worker.stop(sid, token):
                            raise RuntimeError("Requested guest cleanup unresolved")
                        restore_gpu(gpu, permissions, defer_miner=True)
                        stopped.add(sid)
                        print(f"{sid}: stopped by authenticated staging request", flush=True)
                    if len(stopped) < len(args.sessions):
                        time.sleep(1)
            if stopped:
                # A manual stop must never trigger the automated probe on
                # a surviving browser session. The operator observes it live.
                return
            before = time.monotonic()
            if not worker.stop(args.sessions[0], tokens[0]):
                raise RuntimeError("First guest cleanup unresolved")
            print(f"VM A shutdown and network cleanup: {time.monotonic()-before:.1f}s", flush=True)
            restore_gpu(gpus[0], permissions, defer_miner=True)
            survivors = requests[1:]
            with ThreadPoolExecutor(max_workers=len(survivors)) as executor:
                probes = {
                    request.session: executor.submit(verify_boot_stream, resources.running[request.session],
                                                     gpu, request)
                    for request, gpu in zip(survivors, gpus[1:], strict=True)
                }
                for sid, probe in probes.items():
                    print(f"{sid}: video and GPU after stopping A: {probe.result()}", flush=True)
        finally:
            failures = []
            for sid, gpu in zip(args.sessions, gpus):
                runtime = resources.running.get(sid)
                try:
                    if runtime and not worker.stop(sid, runtime.token):
                        raise RuntimeError("Session cleanup remains unresolved")
                    restore_gpu(gpu, permissions, defer_miner=True)
                except (OSError, RuntimeError, subprocess.SubprocessError, KeyError, ValueError) as error:
                    failures.append(f"{gpu.bdf}: {error}")
            if not failures:
                finish_miners(gpus, workspace)
            if failures:
                raise RuntimeError("Manual recovery required: " + "; ".join(failures))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: signal.raise_signal(signal.SIGINT))
    main()
