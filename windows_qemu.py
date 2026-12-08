"""Controlled Windows host launcher for WindowsWorker and its isolated seat."""
import json
import os
from pathlib import Path
import re
from shutil import copyfile, rmtree
import stat
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import UUID, uuid4

from staging_qemu import QemuLauncher
from staging_ubuntu import UbuntuResources
from windows_lease_network import MEDIA_MAC

FIRMWARE = Path("/usr/share/OVMF/OVMF_CODE_4M.secboot.fd")
CPU = "host,hv-time=on,hv-vpindex=on,hv-synic=on,hv-stimer=on"


def qemu_field(path):
    value = str(path)
    if "," in value or "\n" in value:
        raise ValueError("Unexpected QEMU resource path")
    return value


def verify_windows_owner(runtime, session, qmp):
    control = runtime.sockets / "qmp.sock"
    machine = getattr(runtime, "windows_machine_id", None)
    if qmp(control, "query-uuid").get("UUID") != str(machine or session):
        raise RuntimeError("Windows QEMU ownership mismatch")
    if machine and qmp(control, "query-name").get("name") != "pcg-windows-" + str(session):
        raise RuntimeError("Windows QEMU name does not match the active lease")


def command(domain, runtime, disk):
    request = domain.request
    if request.guest != "windows11" or tuple(domain.pci_functions) != (
            request.slot.gpu, request.slot.gpu[:-1] + "1"):
        raise ValueError("Expected a Windows GPU and its audio function")
    if (runtime.media_tap, runtime.egress_tap) != (domain.media_tap, domain.egress_tap):
        raise RuntimeError("Prepared TAPs do not match the domain lease")
    if not runtime.argv_prefix:
        raise RuntimeError("A restricted QEMU execution context is required")
    workspace = runtime.directory.resolve(strict=True)
    sockets = runtime.sockets.resolve(strict=True)
    drive = Path(disk).resolve(strict=True)
    profile = getattr(runtime, "windows_profile", None)
    expected_disk = (profile or workspace) / "session.qcow2"
    if (not drive.is_file() or drive != expected_disk
            or sockets != workspace / "qemu"):
        raise RuntimeError("Unexpected Windows session resource")
    vars_path, tpm_socket = (profile or workspace) / "vars.fd", sockets / "tpm.sock"
    if (vars_path.is_symlink() or not vars_path.is_file() or vars_path.stat().st_nlink != 1
            or tpm_socket.is_symlink() or not tpm_socket.is_socket()):
        raise RuntimeError("Windows firmware or TPM is not ready")
    args = [*runtime.argv_prefix, "qemu-system-x86_64",
            "-no-user-config", "-nodefaults",
            "-name", "pcg-windows-" + str(request.session),
            "-uuid", str(getattr(runtime, "windows_machine_id", None) or request.session),
            "-machine", "q35,accel=kvm,smm=on,hpet=off",
            "-global", "driver=cfi.pflash01,property=secure,value=on",
            "-cpu", CPU, "-m", str(request.ram_mib),
            "-smp", f"{request.vcpus},sockets=1,cores={request.vcpus},threads=1",
            "-display", "none", "-vga", "none",
            "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
            "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={FIRMWARE}",
            "-drive", f"if=pflash,format=raw,unit=1,file={qemu_field(vars_path)}",
            "-chardev", f"socket,id=chrtpm,path={qemu_field(tpm_socket)}",
            "-tpmdev", "emulator,id=tpm0,chardev=chrtpm", "-device", "tpm-crb,tpmdev=tpm0",
            "-drive", f"if=none,id=system,format=qcow2,cache=none,file={qemu_field(drive)}",
            "-device", "ide-hd,drive=system,bus=ide.0,bootindex=0",
            "-qmp", f"unix:{qemu_field(sockets / 'qmp.sock')},server=on,wait=off",
            "-chardev", f"socket,id=qga,path={qemu_field(sockets / 'agent.sock')},server=on,wait=off",
            "-device", "virtio-serial-pci",
            "-device", "virtserialport,chardev=qga,name=org.qemu.guest_agent.0",
            "-audiodev", "none,id=gaming-audio", "-device", "ich9-intel-hda",
            "-device", "hda-output,audiodev=gaming-audio",
            "-device", "pcie-root-port,id=gaming-gpu,chassis=1",
            "-device", f"vfio-pci,host={domain.pci_functions[0]},bus=gaming-gpu,addr=0.0,multifunction=on",
            "-device", f"vfio-pci,host={domain.pci_functions[1]},bus=gaming-gpu,addr=0.1"]
    warm_library_bus = getattr(runtime, "warm_library_bus", None)
    if warm_library_bus:
        if not re.fullmatch(r"[a-zA-Z0-9]{1,15}", warm_library_bus):
            raise ValueError("Invalid warm Windows library controller")
        args.extend(["-device", f"qemu-xhci,id={warm_library_bus}"])
    warm_storage_ports = getattr(runtime, "warm_storage_ports", None)
    if warm_storage_ports:
        if (not isinstance(warm_storage_ports, tuple) or not warm_storage_ports
                or len(set(warm_storage_ports)) != len(warm_storage_ports)
                or any(not re.fullmatch(r"[a-zA-Z0-9-]{1,15}", port)
                       for port in warm_storage_ports)):
            raise ValueError("Invalid warm Windows NVMe storage ports")
        for chassis, port in enumerate(warm_storage_ports, start=2):
            args.extend(["-device",
                         f"pcie-root-port,id={port},chassis={chassis}"])
    for index, tap in enumerate((runtime.media_tap, runtime.egress_tap)):
        if not re.fullmatch(r"[a-zA-Z0-9]{1,15}", tap):
            raise ValueError("Invalid Windows TAP")
        mac = runtime.egress_mac if index == 1 else MEDIA_MAC
        if mac and not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
            raise ValueError("Invalid Windows MAC")
        suffix = f",mac={mac}" if mac else ""
        args.extend(["-netdev", f"tap,id=tap{index},ifname={tap},script=no,downscript=no",
                     "-device", f"virtio-net-pci,netdev=tap{index}{suffix}"])
    if runtime.game_disk is not None:
        game = Path(runtime.game_disk)
        if (game.is_symlink() or not game.is_file()
                or (runtime.game_readonly and game.stat().st_mode & 0o222)
                or (not runtime.game_readonly and game.resolve() != workspace / "game.qcow2")):
            raise RuntimeError("Unexpected Windows library disk")
        # Preserve the PCI addresses of both adapters in persistent profiles.
        if getattr(runtime, "defer_game_disk", False):
            if runtime.game_readonly:
                raise RuntimeError("The deferred game disk must be a private session overlay")
            args.extend(["-device", "qemu-xhci,id=cs2-library-usb"])
        elif runtime.game_readonly:
            args.extend(["-drive", f"if=none,id=games,format=qcow2,readonly=on,file={qemu_field(game)}",
                         "-device", "qemu-xhci,id=games-usb",
                         "-device", "usb-storage,bus=games-usb.0,drive=games,serial=pcg-games"])
        else:
            args.extend(["-drive", f"if=none,id=games,format=qcow2,cache=writeback,file={qemu_field(game)}",
                         "-device", "nvme,drive=games,serial=pcg-games,logical_block_size=512"])
    return args


class WindowsQemuLauncher(QemuLauncher):
    def __init__(self, resources, *, seat, save_qga, prepare_guest=None, defer_game_disk=False):
        super().__init__(resources)
        self.seat = seat
        self.save_qga = save_qga
        self.prepare_guest = prepare_guest
        self.defer_game_disk = defer_game_disk

    def _verify(self, runtime, session):
        control = runtime.sockets / "qmp.sock"
        if not stat.S_ISSOCK(control.lstat().st_mode):
            raise RuntimeError("Windows QMP path is not a socket")
        verify_windows_owner(runtime, session, self.qmp)

    def _verify_cleanup_owner(self, runtime, session):
        verify_windows_owner(runtime, session, self.qmp)

    def load_running(self, session, token):
        runtime = self.resources.load(session, token)
        self._verify(runtime, session)
        return runtime

    def start_or_reconcile(self, domain, token, disk):
        if domain.request.guest != "windows11":
            raise ValueError("Expected a Windows domain")
        session = domain.request.session
        runtime = self.resources.prepare(domain, token)
        runtime.defer_game_disk = self.defer_game_disk
        if getattr(runtime, "windows_profile", None) is not None:
            disk = runtime.windows_profile / "session.qcow2"
        control = runtime.sockets / "qmp.sock"
        if os.path.lexists(control):
            self._verify(runtime, session)
            if self.prepare_guest is not None:
                self.prepare_guest(runtime, domain)
            return
        args = command(domain, runtime, disk)
        with (runtime.directory / "qemu.log").open("ab") as log:
            process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.resources.record_process(runtime, token, process)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Windows QEMU exited before its console opened ({process.returncode})")
            try:
                self._verify(runtime, session)
            except (FileNotFoundError, ConnectionRefusedError, TimeoutError):
                time.sleep(0.1)
                continue
            if self.prepare_guest is not None:
                self.prepare_guest(runtime, domain)
            return
        raise TimeoutError("Windows QMP console did not become ready")

    @classmethod
    def attach_cs2_library(cls, runtime, session):
        control = runtime.sockets / "qmp.sock"
        verify_windows_owner(runtime, session, cls.qmp)
        overlay = runtime.directory / "game.qcow2"
        if (not getattr(runtime, "defer_game_disk", False) or runtime.game_readonly
                or runtime.game_disk != overlay or overlay.is_symlink() or not overlay.is_file()):
            raise RuntimeError("Expected a verified CS2 lease with a private game overlay")
        if getattr(runtime, "cs2_library_attached", False):
            return
        cls.qmp(control, "blockdev-add", {
            "node-name": "cs2-game-overlay", "driver": "qcow2",
            "file": {"driver": "file", "filename": str(overlay)},
        })
        cls.qmp(control, "device_add", {
            "driver": "usb-storage", "id": "cs2-game-disk", "bus": "cs2-library-usb.0",
            "drive": "cs2-game-overlay", "serial": "pcg-games",
        })
        runtime.cs2_library_attached = True

    def run_windows_powershell(self, session, token, args):
        self.load_running(session, token)
        return self.save_qga.run_powershell(session, token, args)

    def start_windows_game(self, session, token):
        runtime = self.load_running(session, token)
        if self.seat.start(session, token, runtime) is not True:
            raise RuntimeError("Windows game launch was not dispatched")

    def start_windows_steam(self, session, token):
        runtime = self.load_running(session, token)
        if self.seat.start_steam(runtime) is not True:
            raise RuntimeError("Steam setup was not dispatched")

    def revoke_windows_stream_and_stop_game(self, session, token):
        runtime = self.resources.load(session, token)
        if self.seat.revoke(session, token, runtime) is not True:
            raise RuntimeError("Windows stream revocation was not verified")
        self._verify(runtime, session)
        if self.seat.stop(session, token, runtime) is not True:
            raise RuntimeError("Windows game exit was not verified")


class WindowsResources(UbuntuResources):
    """Windows provisioning on the existing isolated TAP/lease resource owner."""

    firmware_vars = "/usr/share/OVMF/OVMF_VARS_4M.ms.fd"
    private_files = ("vars.fd", "session.qcow2")

    def __init__(self, *args, tpm_binary, tpm_libraries=None, game_overlay_bytes=None,
                 profile_root=None, profile_account=None, profile_accounts=None,
                 warm_library_bus=None, warm_storage_ports=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tpm_binary = Path(tpm_binary).resolve(strict=True)
        self.tpm_libraries = Path(tpm_libraries).resolve(strict=True) if tpm_libraries else None
        if not os.access(self.tpm_binary, os.X_OK):
            raise ValueError("Expected the trusted swtpm executable")
        self.tpm_processes = {}
        self.game_overlay_bytes = game_overlay_bytes
        self.warm_library_bus = warm_library_bus
        self.warm_storage_ports = warm_storage_ports
        self.profile_root = Path(profile_root) if profile_root is not None else None
        accounts = profile_accounts if profile_accounts is not None else (
            () if profile_account is None else (profile_account,))
        if (not isinstance(accounts, (list, tuple))
                or any(type(account) is not int or account <= 0 for account in accounts)):
            raise ValueError("Expected provisioned Windows profile account IDs")
        self.profile_accounts = frozenset(accounts)
        self.profile_leases = {}
        self.setup_leases = set()
        if self.profile_root is not None:
            device = subprocess.check_output(
                ["findmnt", "-n", "--mountpoint", str(self.profile_root), "-o", "SOURCE"], text=True).strip()
            if device != "/dev/mapper/pcg-windows-profile" or self.profile_root.is_symlink():
                raise RuntimeError("Expected the dedicated encrypted Windows profile mount")
            self.profile_root = self.profile_root.resolve(strict=True)
            if not self.profile_accounts:
                raise ValueError("Expected provisioned Windows profile accounts")

    def select_profile(self, session, account, setup=False):
        if self.profile_root is not None and account in self.profile_accounts:
            self.profile_leases[session] = self.profile_root / str(account)
            if setup:
                self.setup_leases.add(session)
        elif setup:
            raise RuntimeError("Steam setup requires a provisioned persistent profile")

    def _profile(self, runtime, session):
        profile = self.profile_leases.get(session)
        if profile is None:
            return None
        if not profile.exists():
            with TemporaryDirectory(prefix=".profile-", dir=self.profile_root) as temporary:
                seed = Path(temporary) / "profile"
                seed.mkdir(mode=0o750)
                os.chown(seed, 0, self.gid)
                seed.chmod(0o750)
                for name in ("session.qcow2", "vars.fd"):
                    target = seed / name
                    copyfile(runtime.directory / name, target)
                    os.chown(target, self.uid, self.gid)
                    target.chmod(0o600)
                state = seed / "tpm-state"
                state.mkdir(mode=0o700)
                os.chown(state, self.uid, self.gid)
                machine_id = seed / "machine-id"
                machine_id.write_text(f"{uuid4()}\n")
                machine_id.chmod(0o600)
                seed.rename(profile)
        meta = profile.lstat()
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o027:
            raise RuntimeError("Unexpected Windows account profile")
        for name in ("session.qcow2", "vars.fd", "tpm-state"):
            meta = (profile / name).lstat()
            match = stat.S_ISDIR(meta.st_mode) if name == "tpm-state" else (
                stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1)
            if not match or meta.st_uid != self.uid or meta.st_mode & 0o077:
                raise RuntimeError("Unexpected Windows profile state")
        image = profile / "session.qcow2"
        seeded = runtime.directory / "session.qcow2"
        def disk_description(filename):
            data = json.loads(subprocess.check_output(
                ["qemu-img", "info", "-U", "--output=json", str(filename)], timeout=20))
            return data.get("format"), data.get("virtual-size"), data.get("full-backing-filename")
        if disk_description(image) != disk_description(seeded):
            raise RuntimeError("Windows profile disk has an unexpected backing image")
        return profile

    def prepare(self, domain, token):
        if domain.request.guest != "windows11":
            raise ValueError("Expected a Windows resource lease")
        runtime = super().prepare(domain, token)
        if self.uid != 0:
            # The catalog root is intentionally root:kvm 0700 on remote hosts,
            # while the dedicated QEMU account is not in kvm. Grant that exact
            # account traversal only to its own slot and session directories.
            for path, permissions in (
                    (self.workspace.parent, "x"),
                    (self.workspace, "rx"),
                    (runtime.directory, "rx")):
                subprocess.run(
                    ["setfacl", "-m", f"u:{self.uid}:{permissions}", str(path)],
                    check=True, timeout=5, capture_output=True,
                )
        session = domain.request.session
        if self.warm_library_bus is not None:
            runtime.warm_library_bus = self.warm_library_bus
        if self.warm_storage_ports is not None:
            runtime.warm_storage_ports = self.warm_storage_ports
        runtime.windows_profile = self._profile(runtime, session)
        if runtime.windows_profile is not None:
            machine_id = runtime.windows_profile / "machine-id"
            metadata = machine_id.lstat()
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o077:
                raise RuntimeError("Unexpected Windows profile identity file")
            runtime.windows_machine_id = UUID(machine_id.read_text().strip())
        runtime.windows_setup = session in self.setup_leases
        if runtime.windows_profile is not None:
            runtime.allow_forced_stop = False
        if self.game_overlay_bytes is not None and runtime.game_readonly:
            base = runtime.game_disk
            if base is None:
                raise RuntimeError("A writable Windows overlay needs an immutable library")
            disk = runtime.directory / "game.qcow2"
            if os.path.lexists(disk):
                raise RuntimeError("Unexpected existing Windows game overlay")
            subprocess.run(["qemu-img", "create", "-f", "qcow2", "-F", "qcow2",
                            "-b", str(base), str(disk), str(self.game_overlay_bytes)],
                           check=True, timeout=20, capture_output=True)
            os.chown(disk, self.uid, self.gid)
            os.chmod(disk, 0o600)
            runtime.game_disk = disk
            runtime.game_readonly = False
        if session in self.tpm_processes:
            if self.tpm_processes[session].poll() is not None:
                raise RuntimeError("Windows TPM is no longer running")
            return runtime
        state = (runtime.windows_profile or runtime.sockets) / "tpm-state"
        if runtime.windows_profile is None:
            state.mkdir(mode=0o700)
            os.chown(state, self.uid, self.gid)
        socket = runtime.sockets / "tpm.sock"
        if os.path.lexists(socket):
            metadata = socket.lstat()
            if not stat.S_ISSOCK(metadata.st_mode):
                raise RuntimeError("Unexpected Windows TPM control path")
            # A graceful QEMU stop can leave the swtpm control socket behind.
            # The slot lock and the absence of a tracked TPM process above make
            # this exact stale socket safe to retire before rebinding.
            socket.unlink()
        command = [*runtime.argv_prefix]
        if self.tpm_libraries:
            libraries = self.tpm_libraries
            command += ["env", f"LD_LIBRARY_PATH={libraries}:{libraries / 'swtpm'}"]
        command += [str(self.tpm_binary), "socket", "--tpm2", "--tpmstate",
                    f"dir={qemu_field(state)}", "--ctrl", f"type=unixio,path={qemu_field(socket)}"]
        tpm_log_path = runtime.sockets / "tpm.log"
        with tpm_log_path.open("ab") as tpm_log:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=tpm_log, stderr=tpm_log,
                start_new_session=True)
        self.tpm_processes[session] = process
        for _ in range(100):
            if process.poll() is not None:
                detail = ""
                try:
                    detail = tpm_log_path.read_text(errors="replace").strip()[-1200:]
                except OSError:
                    pass
                suffix = f": {detail}" if detail else ""
                raise RuntimeError(f"Windows TPM failed to start{suffix}")
            if socket.is_socket():
                return runtime
            time.sleep(0.1)
        raise TimeoutError("Windows TPM socket did not become ready")

    def revoke_relay(self, runtime, session, token):
        self.load(session, token)
        if runtime.relay is not None:
            raise RuntimeError("Unexpected unscoped relay in Windows runtime")

    def wait_stopped(self, runtime, token):
        if runtime.process is None:
            # No tracked process means the controller cannot attest shutdown.
            # A socket alone is not evidence that its process stopped.
            return runtime.token == token and not os.path.lexists(runtime.sockets / "qmp.sock")
        if super().wait_stopped(runtime, token):
            return True
        if runtime.token != token or runtime.windows_profile is None:
            return False
        # A Windows consent dialog can keep the ACPI shutdown from finishing.
        # Checkpointing has already run. Let Windows close the remaining apps
        # and flush the persistent disk before releasing the lease.
        from windows_save_qga import agent
        try:
            session = UUID(runtime.directory.name)
            verify_windows_owner(runtime, session, QemuLauncher.qmp)
            with agent(runtime.sockets / "agent.sock") as send:
                send("guest-exec", {
                    "path": r"C:\Windows\System32\shutdown.exe",
                    "arg": ["/s", "/f", "/t", "0"],
                    "capture-output": False,
                })
        except (OSError, RuntimeError):
            # The guest agent can disconnect as the first shutdown finishes.
            pass
        return super().wait_stopped(runtime, token)

    def release(self, runtime, session, token):
        self.load(session, token)
        if runtime.process and runtime.process.poll() is None:
            raise RuntimeError("Windows QEMU still owns its resources")
        process = self.tpm_processes.get(session)
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        if not super().release(runtime, session, token):
            return False
        # TPM material lives with the session, never in the shared release.
        state = runtime.sockets / "tpm-state"
        if state.exists():
            rmtree(state)
        self.tpm_processes.pop(session, None)
        self.profile_leases.pop(session, None)
        self.setup_leases.discard(session)
        return True


def windows_worker(leases, resources, *, seat, issue_grant, save_endpoint, build, prepare_guest=None):
    """Compose the host launcher and Vault hook for a qualified seat controller."""
    from windows_save_qga import WindowsSaveQga
    from windows_worker import WindowsWorker

    save_qga = WindowsSaveQga(resources.load, issue_grant)
    launcher = WindowsQemuLauncher(resources, seat=seat, save_qga=save_qga, prepare_guest=prepare_guest)

    def save_seat(session, token):
        return save_qga.prepare(session, token, seat.profiles(session, token), save_endpoint, build)

    return WindowsWorker(leases, launcher, library=resources.game_base, save_seat=save_seat,
                         game_overlay_bytes=resources.game_overlay_bytes, authenticate_first=True)
