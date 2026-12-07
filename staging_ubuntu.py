"""Shared per-session Ubuntu QEMU resources and guest readiness checks."""
from contextlib import ExitStack
from dataclasses import dataclass
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time
from uuid import UUID

from staging_egress import SteamEgress
from staging_network import IsolatedNetwork
from staging_qemu import QemuLauncher
from staging_stream_probe import video_frame
from staging_topology import MULTI_VM_UPLINKS


@dataclass
class Runtime:
    directory: Path
    sockets: Path
    network: IsolatedNetwork
    cid: int
    argv_prefix: tuple
    token: UUID
    process: object = None
    relay: object = None
    game_disk: Path | None = None
    game_readonly: bool = False
    sandbox: bool = True
    steam_cache: Path | None = None
    qa_game_fixture: Path | None = None
    qa_gaming_placement: bool = False
    egress_mac: str | None = None
    uplink_cleanup: ExitStack | None = None
    process_started: float | None = None
    allow_forced_stop: bool = True
    network_created: bool = False
    prepared: bool = False

    @property
    def media_tap(self):
        return self.network.media_tap

    @property
    def egress_tap(self):
        return self.network.egress_tap

    def overlay_bytes(self):
        disks = {"system": self.directory / "session.qcow2"}
        if self.game_disk is not None and not self.game_readonly:
            disks["game"] = self.game_disk
        return {name: path.stat().st_blocks * 512 for name, path in disks.items() if path.is_file()}


def pilot_egress(session, subnet, rig="rig4", media=None, *, windows_media=False,
                 windows_media_port=None):
    ingress = {
        "rig1": "192.168.1.140",
        "rig2": "192.168.1.136",
        "rig3": "192.168.1.115",
        "rig4": "192.168.1.137",
    }.get(rig)
    return SteamEgress(session, subnet, MULTI_VM_UPLINKS[rig],
                       tuple(map(IPv4Address, ("86.125.131.3", "86.124.100.90", "31.97.46.227"))),
                       media, windows_media, windows_media_port,
                       IPv4Address(ingress) if ingress and windows_media else None)


def pin_image(source, target):
    # Expose a read-only inode to QEMU without opening its source directory.
    os.link(source, target, follow_symlinks=False)
    info = target.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o222 or not info.st_mode & 0o004:
        target.unlink()
        raise RuntimeError("Invalid immutable image pin")
    return target


class UbuntuResources:
    firmware_vars = "/usr/share/OVMF/OVMF_VARS_4M.fd"
    private_files = ("vars.fd", "session.qcow2", "browser.iso")

    def __init__(self, workspace, bundle, gpu_by_session, uid, gid, game_base=None, egress=False):
        self.workspace = workspace
        self.bundle = bundle
        self.gpu_by_session = gpu_by_session
        self.uid, self.gid = uid, gid
        self.running = {}
        self.game_base = game_base
        self.egress = egress
        self.media = None
        self.netem = None
        self.relay_directory = None
        self.steam_cache = None
        self.qa_game_fixture = None
        self.pin_readonly_assets = False
        self.retain_private_disk = False

    def prepare(self, domain, token):
        session = domain.request.session
        directory = self.workspace / str(session)
        prior = self.running.get(session)
        if prior:
            if prior.token != token:
                raise RuntimeError("Pilot token changed")
            if not prior.prepared:
                raise RuntimeError("Previous setup must be cleaned up before relaunch")
            return prior
        gpu = self.gpu_by_session[session]
        network = IsolatedNetwork(session, domain.media_tap, domain.egress_tap)
        gid, uid = str(self.gid), str(self.uid)
        sockets = directory / "qemu"
        memlock = (domain.request.ram_mib + 2048) * 1024**2
        runtime = Runtime(directory, sockets, network, 1000 + int(gpu.bdf[5:7], 16),
                          ("ip", "netns", "exec", network.namespace,
                           "prlimit", f"--memlock={memlock}:{memlock}", "--",
                           "setpriv", "--reuid", uid, "--regid", gid, "--clear-groups",
                           "--no-new-privs"), token)
        self.running[session] = runtime
        shutil.copyfile(self.firmware_vars, directory / "vars.fd")
        os.chmod(directory, 0o750)
        os.chown(directory, 0, self.gid)
        sockets.mkdir(mode=0o700)
        os.chown(sockets, self.uid, self.gid)
        for file in self.private_files:
            os.chown(directory / file, self.uid, self.gid)
        runtime.qa_gaming_placement = getattr(self, "qa_gaming_placement", False)
        runtime.steam_cache = self.steam_cache
        if self.qa_game_fixture:
            runtime.qa_game_fixture = pin_image(self.qa_game_fixture, directory / "qa-game-fixture.raw")
        if self.game_base:
            runtime.game_disk = self.game_base
            runtime.game_readonly = True
        if self.pin_readonly_assets:
            if runtime.steam_cache:
                runtime.steam_cache = pin_image(runtime.steam_cache, directory / "steam-client.img")
            if runtime.game_disk:
                runtime.game_disk = pin_image(runtime.game_disk, directory / "game-base.qcow2")
        network.create(self.uid)
        runtime.network_created = True
        if self.egress:
            runtime.egress_mac = f"52:54:00:72:31:{gpu.bdf[5:7]}"
            policy = pilot_egress(session, domain.request.slot.egress, gpu.rig, self.media,
                                  windows_media=domain.request.guest == "windows11",
                                  windows_media_port=domain.request.slot.media_port
                                  if domain.request.guest == "windows11" else None)
            gpu.egress_session = session
            gpu.persist()
            runtime.uplink_cleanup = ExitStack()
            runtime.uplink_cleanup.enter_context(policy.activated(guest_tap=runtime.egress_tap))
            if self.netem:
                # Both endpoints belong to this disposable namespace. Removing
                # the veth/namespace also removes these qdiscs on cleanup.
                if self.media is None:
                    raise RuntimeError("QA netem requires an isolated media lease")
                for interface in ("uplink0", runtime.egress_tap):
                    subprocess.run(["ip", "netns", "exec", network.namespace, "tc",
                                    "qdisc", "add", "dev", interface, "root", "netem",
                                    *self.netem], check=True, timeout=6)
        runtime.prepared = True
        return runtime

    def record_process(self, runtime, token, process):
        if runtime.token != token:
            raise RuntimeError("Cannot record process for a different lease")
        runtime.process = process
        runtime.process_started = time.monotonic()

    def load(self, session, token):
        runtime = self.running[session]
        if runtime.token != token:
            raise RuntimeError("Pilot token changed")
        return runtime

    def relay_path(self, runtime, session):
        return (self.relay_directory or runtime.directory) / f"{session}.sock"

    def ensure_relay(self, runtime, session, token):
        self.load(session, token)
        if runtime.relay and runtime.relay.poll() is None:
            return
        runtime.relay = subprocess.Popen(
            ["python3", str(self.bundle / "stream_relay.py"), str(self.relay_path(runtime, session).parent),
             str(session), str(runtime.cid), "--owner", str(self.uid)],
            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

    def revoke_relay(self, runtime, session, token):
        self.load(session, token)
        (runtime.directory / "verified-video.json").unlink(missing_ok=True)
        if runtime.relay and runtime.relay.poll() is None:
            runtime.relay.terminate()
            runtime.relay.wait(timeout=10)

    def wait_stopped(self, runtime, token):
        if runtime.token != token:
            return False
        if runtime.process:
            started = time.monotonic()
            try:
                runtime.process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                return False
            print(f"{runtime.directory.name}: QEMU exit confirmed after {time.monotonic()-started:.2f}s of waiting",
                  flush=True)
        return True

    def release(self, runtime, session, token):
        self.load(session, token)
        started = time.monotonic()
        if runtime.uplink_cleanup:
            runtime.uplink_cleanup.close()
        if runtime.network_created:
            runtime.network.cleanup()
            runtime.network_created = False
        gpu = self.gpu_by_session[session]
        gpu.egress_session = None
        gpu.persist()
        print(f"{session}: overlay bytes before cleanup {json.dumps(runtime.overlay_bytes())}", flush=True)
        if self.retain_private_disk:
            return False
        for name in ("session.qcow2", "browser.iso", "vars.fd", "game.qcow2", "game-base.qcow2", "steam-client.img"):
            (runtime.directory / name).unlink(missing_ok=True)
        print(f"{session}: session resources cleaned in {time.monotonic()-started:.2f}s", flush=True)
        return True


def qga(path, command, arguments=None):
    import socket

    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(6)
        conn.connect(str(path))
        with conn.makefile("rwb") as wire:
            wire.write(json.dumps({"execute": command, "arguments": arguments or {}}).encode() + b"\n")
            wire.flush()
            reply = json.loads(wire.readline())
            if "error" in reply:
                raise RuntimeError(reply["error"])
            return reply["return"]


def guest_command(runtime, executable, args, timeout=10):
    import base64

    console = runtime.sockets / "agent.sock"
    response = qga(console, "guest-exec", {
        "path": executable,
        "arg": args,
        "capture-output": True,
    })
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = qga(console, "guest-exec-status", {"pid": response["pid"]})
        if result.get("exited"):
            if result.get("exitcode") != 0:
                raise RuntimeError(f"Guest command failed: {executable} (exit {result.get('exitcode')})")
            if result.get("out-truncated"):
                raise RuntimeError("Guest command output was truncated")
            return base64.b64decode(result.get("out-data", ""), validate=True).decode().strip()
        time.sleep(0.5)
    raise TimeoutError(f"Guest command did not exit: {executable}")


GAMING_ISOLATION_CHECK = """
from pathlib import Path
import pwd
import subprocess

def deny(reason):
    print("PCG_ISOLATION_DENIED: " + reason)
    raise SystemExit(0)


player = pwd.getpwnam("gaming")
uid = str(player.pw_uid)
if not player.pw_uid or Path(player.pw_dir).stat().st_mode & 0o077:
    deny("Player identity or home permissions changed")
if subprocess.check_output(["id", "-G", "gaming"], text=True).split() != [str(player.pw_gid)]:
    deny("Unexpected player groups")
if subprocess.run(["sudo", "-n", "-l", "-U", "gaming", "--", "/usr/bin/true"],
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
    deny("Player has sudo privileges")
if subprocess.run(["systemctl", "is-active", "--quiet", "ssh.service", "ssh.socket"]).returncode == 0:
    deny("Guest SSH is active")
if "nosuid" not in subprocess.check_output(
    ["findmnt", "-n", "-o", "OPTIONS", "--mountpoint", "/"], text=True
).strip().split(","):
    deny("Guest root filesystem permits privilege-bearing files")
base = Path("/mnt/pcg-games-base")
games = {271590: "Grand Theft Auto V", 3240220: "Grand Theft Auto V Enhanced"}
published = [name for app, name in games.items() if (base / f"steamapps/appmanifest_{app}.acf").is_file()]
if len(published) != 1:
    deny("Unexpected published game library")
for mount in (str(base), "/opt/pcg-steam-client"):
    options = subprocess.check_output(["findmnt", "-n", "-o", "OPTIONS", "--mountpoint", mount],
                                      text=True).strip().split(",")
    if not {"ro", "nodev", "nosuid"} <= set(options):
        deny("A shared asset is writable or privileged")
overlay = subprocess.check_output(
    ["findmnt", "-n", "-o", "FSTYPE,OPTIONS", "--mountpoint", "/mnt/pcg-games"], text=True
).strip().split()
if len(overlay) != 2 or overlay[0] != "overlay" or not {
    "rw", "nosuid", "nodev", "lowerdir=/mnt/pcg-games-base",
    "upperdir=/var/lib/pcg-game-overlay/upper",
    "workdir=/var/lib/pcg-game-overlay/work",
} <= set(overlay[1].split(",")):
    deny("The Steam install path is not backed by its private overlay")
seen = False
initial_user_namespace = Path("/proc/1/ns/user").stat().st_ino
for process in Path("/proc").iterdir():
    if not process.name.isdecimal():
        continue
    try:
        for thread in (process / "task").iterdir():
            status = dict(line.split(":", 1) for line in (thread / "status").read_text().splitlines())
            if uid not in status["Uid"].split():
                continue
            if set(status["Uid"].split()) != {uid}:
                deny("Unexpected mixed player credentials")
            if (thread / "ns/user").stat().st_ino == initial_user_namespace:
                if any(int(status[key], 16) for key in ("CapPrm", "CapEff", "CapAmb")):
                    name = "".join(char for char in status["Name"].strip()
                                   if char.isascii() and (char.isalnum() or char in "-_"))
                    deny("Player has capabilities in the guest's initial namespace: " + name)
            seen = True
    except (FileNotFoundError, ProcessLookupError):
        continue
if not seen:
    deny("No player process to verify")
print("PCG_SESSION_ISOLATED")
"""


def verify_gaming_isolation(runtime):
    try:
        receipt = guest_command(runtime, "/usr/bin/python3", ["-c", GAMING_ISOLATION_CHECK], 12)
        status = Path(f"/proc/{runtime.process.pid}/status").read_text().splitlines()
        host_vsock = subprocess.check_output(["ss", "-H", "-l", "-A", "vsock"], text=True, timeout=5)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Unable to verify disposable guest isolation") from exc
    if receipt.startswith("PCG_ISOLATION_DENIED: "):
        raise RuntimeError(receipt)
    if receipt != "PCG_SESSION_ISOLATED":
        raise RuntimeError("Guest did not confirm disposable session isolation")
    if not {"NoNewPrivs:	1", "Seccomp:	2"} <= set(status):
        raise RuntimeError("QEMU is missing the expected host process restrictions")
    if host_vsock.strip():
        raise RuntimeError("Unexpected listening vsock service on the host")


def guest_gpu(runtime, query="name,uuid,driver_version"):
    return guest_command(runtime, "/usr/bin/nvidia-smi",
                         ["--query-gpu=" + query, "--format=csv,noheader,nounits"])


STEAM_CONNECTIVITY = """
import socket, urllib.request
host = "store.steampowered.com"
records = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
assert records, "Steam DNS lookup failed"
with urllib.request.urlopen("https://" + host + "/", timeout=12) as response:
    print(f"Steam HTTPS {response.status}; IPv4 DNS resolved")
"""


def probe_steam_network(runtime):
    return guest_command(runtime, "/usr/bin/python3", ["-c", STEAM_CONNECTIVITY], timeout=25)


def probe_nvenc(runtime, session, *, relay_path=None):
    def active_encoders():
        output = guest_gpu(runtime, "encoder.stats.sessionCount")
        if not output.isdecimal():
            raise RuntimeError("Invalid NVENC count for a single-GPU guest")
        return int(output)

    return video_frame(relay_path or runtime.directory / f"{session}.sock", session,
                       verify_encoder=active_encoders)


def wait_desktop(runtime, gpu):
    path = runtime.sockets / "serial.log"
    deadline = runtime.process_started + 300
    while time.monotonic() < deadline:
        if not runtime.process or runtime.process.poll() is not None:
            raise RuntimeError("QEMU exited during guest startup")
        serial = path.read_text(errors="replace")[-65536:] if path.exists() else ""
        failure = re.search(r"GAMING_STREAM_BOOTSTRAP_FAILED phase=([a-z-]+) exit=([0-9]+)", serial)
        if failure:
            raise RuntimeError(f"{runtime.directory.name}: guest bootstrap failed at "
                               f"{failure[1]} (exit {failure[2]})")
        if "GAMING_STREAM_BOOTSTRAP_FAILED" in serial:
            raise RuntimeError(f"{runtime.directory.name}: guest bootstrap failed")
        if "GAMING_STREAM_BOOTSTRAPPED" in serial:
            identity = guest_gpu(runtime)
            if gpu.uuid not in identity or "NVIDIA GeForce RTX" not in identity:
                raise RuntimeError(f"Unexpected guest identity: {identity}")
            return identity, round(time.monotonic() - runtime.process_started, 2)
        time.sleep(2)
    raise TimeoutError("Guest desktop readiness not confirmed")


def verify_boot_stream(runtime, gpu, request, *, relay_path=None, webrtc=False):
    identity, ready_seconds = wait_desktop(runtime, gpu)
    qmp = runtime.sockets / "qmp.sock"
    vcpus = len(QemuLauncher.qmp(qmp, "query-cpus-fast"))
    memory_bytes = QemuLauncher.qmp(qmp, "query-memory-size-summary")["base-memory"]
    if vcpus != request.vcpus or memory_bytes != request.ram_mib * 1024**2:
        raise RuntimeError("QEMU resources do not match the staging lease")
    if webrtc:
        evidence = json.loads(guest_command(
            runtime, "/usr/sbin/runuser", ["-u", "gaming", "--",
                         "/opt/selkies/bin/python", "/run/browser-seed/webrtc-local-probe.py"], timeout=52))
        if evidence.get("transport") != "udp" or not evidence.get("nvenc_sessions"):
            raise RuntimeError("WebRTC/NVENC guest readiness check failed")
    else:
        evidence = probe_nvenc(runtime, request.session, relay_path=relay_path)
    return {**evidence, "gpu_identity": identity, "qemu_to_ready_seconds": ready_seconds,
            "vcpus": vcpus, "ram_mib": memory_bytes // 1024**2,
            "overlay_allocated_bytes": runtime.overlay_bytes(),
            "qemu_to_verified_video_seconds": round(time.monotonic() - runtime.process_started, 2)}

