"""Controlled Windows host launcher for WindowsWorker and its isolated seat."""
import os
from pathlib import Path
import re
from shutil import rmtree
import stat
import subprocess
import time

from staging_qemu import QemuLauncher
from staging_ubuntu import UbuntuResources

FIRMWARE = Path("/usr/share/OVMF/OVMF_CODE_4M.secboot.fd")
CPU = "host,hv-time=on,hv-vpindex=on,hv-synic=on,hv-stimer=on"


def qemu_field(path):
    value = str(path)
    if "," in value or "\n" in value:
        raise ValueError("Unexpected QEMU resource path")
    return value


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
    if (not drive.is_file() or drive != workspace / "session.qcow2"
            or sockets != workspace / "qemu"):
        raise RuntimeError("Unexpected Windows session resource")
    vars_path, tpm_socket = workspace / "vars.fd", sockets / "tpm.sock"
    if (vars_path.is_symlink() or not vars_path.is_file() or vars_path.stat().st_nlink != 1
            or tpm_socket.is_symlink() or not tpm_socket.is_socket()):
        raise RuntimeError("Windows firmware or TPM is not ready")
    args = [*runtime.argv_prefix, "qemu-system-x86_64",
            "-no-user-config", "-nodefaults",
            "-name", "pcg-windows-" + str(request.session), "-uuid", str(request.session),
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
    if runtime.game_disk is not None:
        game = Path(runtime.game_disk)
        if (game.is_symlink() or not game.is_file()
                or (runtime.game_readonly and game.stat().st_mode & 0o222)
                or (not runtime.game_readonly and game.resolve() != workspace / "game.qcow2")):
            raise RuntimeError("Unexpected Windows library disk")
        readonly = ",readonly=on" if runtime.game_readonly else ""
        args.extend(["-drive", f"if=none,id=games,format=qcow2,cache=none,file={qemu_field(game)}{readonly}",
                     "-device", "ide-hd,drive=games,bus=ide.1,serial=pcg-games"])
    for index, tap in enumerate((runtime.media_tap, runtime.egress_tap)):
        if not re.fullmatch(r"[a-zA-Z0-9]{1,15}", tap):
            raise ValueError("Invalid Windows TAP")
        mac = runtime.egress_mac if index == 1 else None
        if mac and not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
            raise ValueError("Invalid Windows MAC")
        suffix = f",mac={mac}" if mac else ""
        args.extend(["-netdev", f"tap,id=tap{index},ifname={tap},script=no,downscript=no",
                     "-device", f"virtio-net-pci,netdev=tap{index}{suffix}"])
    return args


class WindowsQemuLauncher(QemuLauncher):
    def __init__(self, resources, *, seat, save_qga):
        super().__init__(resources)
        self.seat = seat
        self.save_qga = save_qga

    def _verify(self, runtime, session):
        control = runtime.sockets / "qmp.sock"
        if not stat.S_ISSOCK(control.lstat().st_mode):
            raise RuntimeError("Windows QMP path is not a socket")
        if self.qmp(control, "query-uuid")["UUID"] != str(session):
            raise RuntimeError("Windows QEMU ownership mismatch")

    def load_running(self, session, token):
        runtime = self.resources.load(session, token)
        self._verify(runtime, session)
        return runtime

    def start_or_reconcile(self, domain, token, disk):
        if domain.request.guest != "windows11":
            raise ValueError("Expected a Windows domain")
        session = domain.request.session
        runtime = self.resources.prepare(domain, token)
        control = runtime.sockets / "qmp.sock"
        if os.path.lexists(control):
            self._verify(runtime, session)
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
            return
        raise TimeoutError("Windows QMP console did not become ready")

    def run_windows_powershell(self, session, token, args):
        self.load_running(session, token)
        return self.save_qga.run_powershell(session, token, args)

    def start_windows_game(self, session, token):
        runtime = self.load_running(session, token)
        if self.seat.start(session, token, runtime) is not True:
            raise RuntimeError("Windows game launch was not verified")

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

    def __init__(self, *args, tpm_binary, tpm_libraries=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tpm_binary = Path(tpm_binary).resolve(strict=True)
        self.tpm_libraries = Path(tpm_libraries).resolve(strict=True) if tpm_libraries else None
        if not os.access(self.tpm_binary, os.X_OK):
            raise ValueError("Expected the trusted swtpm executable")
        self.tpm_processes = {}

    def prepare(self, domain, token):
        if domain.request.guest != "windows11":
            raise ValueError("Expected a Windows resource lease")
        runtime = super().prepare(domain, token)
        session = domain.request.session
        if session in self.tpm_processes:
            if self.tpm_processes[session].poll() is not None:
                raise RuntimeError("Windows TPM is no longer running")
            return runtime
        state = runtime.sockets / "tpm-state"
        state.mkdir(mode=0o700)
        os.chown(state, self.uid, self.gid)
        socket = runtime.sockets / "tpm.sock"
        command = [*runtime.argv_prefix]
        if self.tpm_libraries:
            libraries = self.tpm_libraries
            command += ["env", f"LD_LIBRARY_PATH={libraries}:{libraries / 'swtpm'}"]
        command += [str(self.tpm_binary), "socket", "--tpm2", "--tpmstate",
                    f"dir={qemu_field(state)}", "--ctrl", f"type=unixio,path={qemu_field(socket)}"]
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        self.tpm_processes[session] = process
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("Windows TPM failed to start")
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
        return True


def windows_worker(leases, resources, *, seat, issue_grant, save_endpoint, build):
    """Compose the host launcher and Vault hook for a qualified seat controller."""
    from windows_save_qga import WindowsSaveQga
    from windows_worker import WindowsWorker

    save_qga = WindowsSaveQga(resources.load, issue_grant)
    launcher = WindowsQemuLauncher(resources, seat=seat, save_qga=save_qga)

    def save_seat(session, token):
        return save_qga.prepare(session, token, seat.profiles(session, token), save_endpoint, build)

    return WindowsWorker(leases, launcher, library=resources.game_base, save_seat=save_seat)
