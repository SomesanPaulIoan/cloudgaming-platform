"""Run one isolated Windows installer on Rig 2, before reserving a physical GPU."""
import argparse
from pathlib import Path
from contextlib import contextmanager, nullcontext
from ipaddress import IPv4Address, IPv4Network
from uuid import uuid4
import sys
from hashlib import file_digest
import json
import os
import pwd
import shutil
import signal
import socket
import stat
import subprocess
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from staging_egress import SteamEgress
from staging_topology import RIG_SLOTS
from windows_seat_storage import SeatStorage
from windows_storage import AUXILIARY_BYTES, host_reserve, qcow_measure

RIG = "paul-ioan-somesan-rig-ai-2"
MICROSOFT_LTSC_EN_US = "67cec5865eaa037a72ddc633a717a10a2bed50778862267223ddb9c60ef5da68"
PASSWORDLESS_QEMU_USER = pwd.getpwuid(os.getuid()).pw_name


def check_iso(path, expected):
    path = path.resolve(strict=True)
    with path.open("rb") as source:
        if file_digest(source, "sha256").hexdigest() != expected.casefold():
            raise ValueError(f"Checksum mismatch for {path.name}")
        source.seek(32769)
        if source.read(5) != b"CD001":
            raise ValueError(f"{path.name} is not an ISO image")
    return path


def qmp_command(sock, command, arguments=None, *, timeout=3):
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(timeout)
        channel.connect(str(sock))
        with channel.makefile("rwb", buffering=0) as io:
            json.loads(io.readline())
            for name, args in (("qmp_capabilities", {}), (command, arguments or {})):
                io.write(json.dumps({"execute":name,"arguments":args}).encode() + b"\n")
                for line in io:
                    message = json.loads(line)
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    if "return" in message:
                        break


def wait_socket(sock, process):
    for _ in range(100):
        if sock.is_socket():
            return
        if process.poll() is not None:
            raise RuntimeError(f"Subprocess exited: {process.returncode}")
        time.sleep(.1)
    raise RuntimeError(f"Socket did not become ready: {sock.name}")


@contextmanager
def qa_uplink(*, client_build=False):
    route = json.loads(subprocess.check_output(["ip","-4","-j","route","get","1.1.1.1"]))
    if len(route) != 1 or route[0].get("dev") != "eno1":
        raise RuntimeError("Unexpected Rig 2 uplink")
    network = "172.31.254.244/30" if client_build else "172.31.254.240/30"
    egress = SteamEgress(uuid4(), IPv4Network(network), "eno1",
                         tuple(map(IPv4Address, ("31.97.46.227", "82.29.168.56", "192.168.1.136"))))

    def privileged(args, **kwargs):
        return subprocess.run(["sudo","-n",*args],**kwargs)

    egress.preflight(privileged)
    privileged(["ip","netns","add",egress.namespace],check=True,timeout=10)
    try:
        privileged(["ip","-n",egress.namespace,"link","set","lo","up"],check=True,timeout=10)
        with egress.activated(privileged):
            yield egress.namespace
    finally:
        privileged(["ip","netns","delete",egress.namespace],check=True,timeout=10)


def run(workspace, media, virtio, virtio_hash, tpm, resume=False, qa_egress=False,
        guest_devices=False, vfio_slot_01=False, seat_release=None, hyperv_clock=False, client_build=False,
        readonly_library=None, vfio_bdf=None, windows_sha256=None, answer_image=None,
        unattend_image=None):
    if socket.gethostname().split(".")[0] != RIG or os.getuid() == 0:
        raise RuntimeError("Use the unprivileged development account on Rig 2")
    if vfio_bdf is not None:
        selected_gpu = RIG_SLOTS["rig2"].get(vfio_bdf)
        if vfio_slot_01 or not client_build or not selected_gpu or selected_gpu.quarantine_reason:
            raise ValueError("Expected one eligible GPU for an isolated client image")
        vfio_slot_01 = True
    gpu_bdf = vfio_bdf or "0000:01:00.0"
    gpu_group = RIG_SLOTS["rig2"][gpu_bdf].group
    if hyperv_clock and not (resume and vfio_slot_01 and qa_egress and guest_devices and not seat_release):
        raise ValueError("Clock selection is restricted to the existing private Windows QA seat")
    if qa_egress and not resume:
        raise ValueError("Egress is reserved for the installed QA guest")
    if client_build and not (resume and qa_egress and guest_devices and not seat_release):
        raise ValueError("Client image preparation requires an installed isolated builder")
    os.umask(0o077)
    media = check_iso(media, windows_sha256 or MICROSOFT_LTSC_EN_US)
    virtio = check_iso(virtio, virtio_hash)
    answer = None
    if answer_image is not None:
        answer = Path(answer_image).resolve(strict=True)
        metadata = answer.lstat()
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                or metadata.st_mode & 0o077):
            raise ValueError("Expected a private FAT answer image")
    unattend = None
    if unattend_image is not None:
        unattend = Path(unattend_image).resolve(strict=True)
        metadata = unattend.lstat()
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                or metadata.st_mode & 0o077):
            raise ValueError("Expected a private unattend floppy image")
    if not resume:
        workspace.mkdir(mode=0o700)
    workspace = workspace.resolve(strict=True)
    if workspace.stat().st_uid != os.getuid() or workspace.stat().st_mode & 0o077:
        raise RuntimeError("Windows QA workspace must be private")
    free = shutil.disk_usage(workspace)
    disk = workspace / "windows.qcow2"
    gta_install = workspace / "game-library/enhanced-install-qa.qcow2"
    preserve_gta_install = resume and vfio_slot_01 and not seat_release and gta_install.exists()
    shared_games = None
    if seat_release:
        if not (resume and vfio_slot_01 and guest_devices):
            raise ValueError("Seat releases require the installed VFIO pilot and guest devices")
        root, session, windows_version, games_version = seat_release
    committed = disk.stat().st_blocks * 512 if resume and not seat_release else 0
    remaining = max(0, 100 * 1024**3 - committed)
    reserve = free.total // 5
    if not resume:
        reserve = host_reserve(free.total, windows=True) + AUXILIARY_BYTES
        remaining = qcow_measure(96 * 1024**3)
    if preserve_gta_install:
        if gta_install.is_symlink() or not gta_install.is_file():
            raise RuntimeError("Unexpected GTA install disk")
        info = json.loads(subprocess.check_output(
            ["qemu-img", "info", "--force-share", "--output=json", str(gta_install)], timeout=10))
        if info["format"] != "qcow2" or info["virtual-size"] != 125 * 1024**3 or info.get("backing-filename"):
            raise RuntimeError("Unexpected GTA install disk format")
        # Single-slot QA capacity already approved when this install disk was attached.
        reserve = free.total * 15 // 100
        maximum = json.loads(subprocess.check_output(
            ["qemu-img", "measure", "--output=json", "-O", "qcow2",
             "--size", str(info["virtual-size"])], timeout=10))["fully-allocated"]
        remaining += max(0, maximum - gta_install.stat().st_blocks * 512)
    if not seat_release and free.free < reserve + remaining:
        raise RuntimeError("Insufficient capacity for a 96 GiB QA guest and host reserve")
    with open("/proc/meminfo") as info:
        available = next(int(line.split()[1]) for line in info if line.startswith("MemAvailable:"))
    if available < 48 * 1024**2:
        raise RuntimeError("Insufficient idle RAM for the QA installer and host reserve")
    tpm = tpm.resolve(strict=True)
    tpm_bin = tpm / "usr/bin/swtpm"
    libraries = tpm / "usr/lib/x86_64-linux-gnu"
    env = {**os.environ, "LD_LIBRARY_PATH": f"{libraries}:{libraries / 'swtpm'}"}
    vars_file = workspace / "ovmf-vars.fd"
    state = workspace / "tpm"
    if resume:
        old_qmp = Path((workspace / "qmp-path").read_text().strip())
        for old_socket in (old_qmp, workspace / "vnc.sock", workspace / "guest-agent.sock",
                           workspace / "guest-agent-transport.sock"):
            if old_socket.is_socket():
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(1)
                    try:
                        client.connect(str(old_socket))
                    except ConnectionRefusedError:
                        old_socket.unlink()
                    else:
                        raise RuntimeError("Previous VM still owns its console")
        if seat_release:
            seat = SeatStorage(root).prepare("01", session, windows_version, games_version)
            disk = seat / "system-overlay.qcow2"
            shared_games = seat / "games-overlay.qcow2"
        if not (disk.is_file() and vars_file.is_file() and state.is_dir()):
            raise RuntimeError("Windows installation disk, firmware or TPM state missing")
    else:
        state.mkdir(mode=0o700)
        shutil.copyfile("/usr/share/OVMF/OVMF_VARS_4M.ms.fd", vars_file)
        subprocess.run(["qemu-img","create","-f","qcow2",str(disk),"96G"],check=True)
    vfio = []
    if vfio_slot_01:
        if not (resume and qa_egress) or any(
            (Path("/sys/bus/pci/devices") / f"{gpu_bdf[:-1]}{fn}" / "driver").resolve(strict=True).name
            != "vfio-pci" for fn in (0, 1)
        ):
            raise RuntimeError("Expected the prepared Rig 2 GPU and audio function on VFIO")
        if client_build:
            holder = subprocess.run(["sudo", "-n", "fuser", "-s", f"/dev/vfio/{gpu_group}"],
                                    timeout=8, capture_output=True)
            if holder.returncode != 1 or holder.stderr or holder.stdout:
                raise RuntimeError("The dedicated Windows GPU is still owned")
        vfio = ["-device", "pcie-root-port,id=qa-gpu,chassis=1",
                "-device", f"vfio-pci,host={gpu_bdf},bus=qa-gpu,addr=0.0,multifunction=on",
                "-device", f"vfio-pci,host={gpu_bdf[:-1]}1,bus=qa-gpu,addr=0.1"]
    game_devices = []
    game_disk = workspace / "game-library/seat01-preparation.qcow2"
    if shared_games is not None:
        game_devices = ["-drive", f"if=none,id=qa-games,format=qcow2,cache=none,file={shared_games}",
                        "-device", "usb-storage,id=qa-game-disk,drive=qa-games,bus=pcg-usb.0,serial=PCGQAGAMES01"]
    elif resume and vfio_slot_01 and game_disk.exists():
        if not guest_devices or not game_disk.is_file() or game_disk.is_symlink():
            raise RuntimeError("Invalid Windows QA game overlay")
        image = json.loads(subprocess.check_output(
            ["qemu-img", "info", "--output=json", str(game_disk)], text=True, timeout=10))
        expected = game_disk.parent / "base-empty-v1.qcow2"
        if (image.get("format") != "qcow2" or image.get("full-backing-filename") != str(expected)
                or image.get("virtual-size") != 8 * 1024**3 or expected.stat().st_mode & 0o222):
            raise RuntimeError("Unexpected Windows QA game disk backing chain")
        if free.free < reserve + remaining + 9 * 1024**3:
            raise RuntimeError("Insufficient host headroom for the attached game disk")
        game_devices = ["-drive", f"if=none,id=qa-games,format=qcow2,file={game_disk}",
                        "-device", "usb-storage,id=qa-game-disk,drive=qa-games,bus=pcg-usb.0,serial=PCGQAGAMES01"]
    if preserve_gta_install:
        game_devices += ["-drive", f"if=none,id=qa-gta-enhanced,format=qcow2,file={gta_install}",
                         "-device", "usb-storage,id=qa-gta-drive,drive=qa-gta-enhanced,bus=pcg-usb.0,serial=PCGQAGTA125"]
    if readonly_library is not None:
        library = readonly_library.resolve(strict=True)
        if (not resume or not guest_devices or game_devices or library.stat().st_mode & 0o222
                or not library.is_file() or "," in str(library) or "\n" in str(library)):
            raise RuntimeError("Expected one prebuilt read-only library for the QA guest")
        game_devices = ["-drive", f"if=none,id=games,format=qcow2,readonly=on,file={library}",
                        "-device", "usb-storage,id=readonly-games,drive=games,bus=pcg-usb.0,serial=pcg-games"]
    audio_devices = ["-audiodev", "none,id=qa-audio", "-device", "ich9-intel-hda",
                     "-device", "hda-output,audiodev=qa-audio"] if vfio_slot_01 else []
    network_scope = qa_uplink(client_build=client_build) if qa_egress else nullcontext()
    with tempfile.TemporaryDirectory(prefix="pcg-v2-qmp-") as temporary, network_scope as netns:
        sockets = Path(temporary)
        qmp, tpm_socket = sockets / "qmp", sockets / "tpm"
        (workspace / "qmp-path").write_text(str(qmp) + "\n")
        emulator = subprocess.Popen([str(tpm_bin),"socket","--tpm2","--tpmstate",f"dir={state}",
                                     "--ctrl",f"type=unixio,path={tpm_socket}","--terminate"],env=env)
        qemu = None
        agent_relay = None
        try:
            wait_socket(tpm_socket,emulator)
            enter = ["sudo","-n","ip","netns","exec",netns] if netns else []
            network = ["-netdev","user,id=qa,ipv6=off","-device","virtio-net-pci,netdev=qa"] if netns else ["-nic","none"]
            devices = []
            if guest_devices or answer is not None:
                devices += ["-device", "qemu-xhci,id=pcg-usb"]
            if guest_devices:
                devices += [
                    "-device","usb-tablet,bus=pcg-usb.0",
                    "-chardev",f"socket,id=qga,path={workspace / 'guest-agent-transport.sock'},server=on,wait=off",
                    "-device","virtio-serial-pci","-device","virtserialport,chardev=qga,name=org.qemu.guest_agent.0",
                ]
            if answer is not None:
                devices += [
                    "-drive", f"if=none,id=answer,format=raw,readonly=on,file={answer}",
                    "-device", "usb-storage,id=answer-disk,drive=answer,bus=pcg-usb.0,serial=PCGBUILD",
                ]
            if unattend is not None:
                devices += [
                    "-drive", f"if=none,id=unattend,format=raw,readonly=on,file={unattend}",
                    "-device", "isa-fdc,id=fdc",
                    "-device", "floppy,drive=unattend,bus=fdc.0,unit=0",
                ]
            launcher = ["sudo", "-n", "-u", PASSWORDLESS_QEMU_USER, "-g", "kvm"]
            if vfio_slot_01:
                launcher = ["prlimit", "--memlock=19327352832:19327352832", "--",
                            "setpriv", "--reuid", str(os.getuid()), "--regid", "kvm",
                            "--clear-groups", "--no-new-privs"]
            qemu = subprocess.Popen([*enter, *launcher, "qemu-system-x86_64",
                "-name","pcg-v2-windows-installer","-machine","q35,accel=kvm,smm=on",
                "-global","driver=cfi.pflash01,property=secure,value=on","-cpu",
                "host" + (",hv-time=on,hv-vpindex=on,hv-synic=on,hv-stimer=on" if hyperv_clock else ""),
                "-m","16384","-smp","8,sockets=1,cores=8,threads=1","-no-user-config","-nodefaults",
                "-drive","if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd",
                "-drive",f"if=pflash,format=raw,unit=1,file={vars_file}",
                "-chardev",f"socket,id=chrtpm,path={tpm_socket}",
                "-tpmdev","emulator,id=tpm0,chardev=chrtpm","-device","tpm-crb,tpmdev=tpm0",
                "-drive",f"if=none,id=system,format=qcow2,cache=none,file={disk}",
                "-device",f"ide-hd,drive=system,bus=ide.0,bootindex={0 if resume else 1}",
                "-drive",f"if=none,id=install,media=cdrom,readonly=on,file={media}",
                "-device",f"ide-cd,drive=install,bus=ide.1,bootindex={1 if resume else 0}",
                "-drive",f"if=none,id=virtio,media=cdrom,readonly=on,file={virtio}",
                "-device","ide-cd,drive=virtio,bus=ide.2",
                "-device","VGA",*vfio,*devices,*game_devices,*audio_devices,"-vnc",f"unix:{workspace / 'vnc.sock'}",*network,
                "-qmp",f"unix:{qmp},server=on,wait=off","-display","none","-S",
            ])
            wait_socket(qmp,qemu)
            if guest_devices:
                transport = workspace / "guest-agent-transport.sock"
                wait_socket(transport, qemu)
                agent_relay = subprocess.Popen([
                    sys.executable, str(Path(__file__).with_name("windows-guest-agent-relay.py")),
                    str(transport), str(workspace / "guest-agent.sock"),
                ])
                wait_socket(workspace / "guest-agent.sock", agent_relay)
            qmp_command(qmp, "cont", timeout=90 if vfio_bdf else 25)
            for _ in range(0 if resume else 4):
                time.sleep(1)
                qmp_command(qmp,"send-key",{"keys":[{"type":"qcode","data":"ret"}]})
            print("Isolated Windows VM booted; waiting for setup.",flush=True)
            return qemu.wait()
        finally:
            if qemu and qemu.poll() is None:
                try:
                    qmp_command(qmp, "system_powerdown")
                    qemu.wait(timeout=60)
                except (OSError, TimeoutError, subprocess.TimeoutExpired):
                    print("Guest shutdown did not complete. Stopping the QEMU process.",
                          file=sys.stderr, flush=True)
                    try:
                        qmp_command(qmp, "quit")
                        qemu.wait(timeout=10)
                    except (OSError, TimeoutError, subprocess.TimeoutExpired):
                        qemu.terminate()
                        qemu.wait(timeout=10)
            if emulator.poll() is None:
                emulator.terminate()
            emulator.wait(timeout=10)
            if agent_relay and agent_relay.poll() is None:
                agent_relay.terminate()
                agent_relay.wait(timeout=10)


def interrupted(_number,_frame):
    raise SystemExit(130)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workspace",type=Path)
    cli.add_argument("media",type=Path)
    cli.add_argument("virtio",type=Path)
    cli.add_argument("virtio_hash")
    cli.add_argument("tpm",type=Path)
    cli.add_argument("--resume",action="store_true")
    cli.add_argument("--qa-egress",action="store_true")
    cli.add_argument("--guest-devices",action="store_true")
    cli.add_argument("--vfio-slot-01",action="store_true")
    cli.add_argument("--vfio-bdf")
    cli.add_argument("--hyperv-clock", action="store_true")
    cli.add_argument("--client-build", action="store_true")
    cli.add_argument("--readonly-library", type=Path)
    cli.add_argument("--windows-sha256")
    cli.add_argument("--answer-image", type=Path)
    cli.add_argument("--unattend-image", type=Path)
    cli.add_argument("--seat-release", nargs=4, metavar=("ROOT", "SESSION", "WINDOWS", "GAMES"))
    signal.signal(signal.SIGTERM,interrupted)
    raise SystemExit(run(**vars(cli.parse_args())))
