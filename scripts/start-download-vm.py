"""Start a temporary GPU-less Windows VM for interactive Steam downloads."""
from argparse import ArgumentParser
from pathlib import Path
from uuid import uuid4
import json
import os
import shutil
import socket
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "runtime/win11pro-golden-20261205/windows.qcow2"
TPM = ROOT / "runtime/tpm-root"
OVMF = Path("/usr/share/OVMF/OVMF_CODE_4M.secboot.fd")


def wait_socket(path, process):
    for _ in range(100):
        if path.is_socket():
            return
        if process.poll() is not None:
            raise RuntimeError(f"QEMU exited with status {process.returncode}")
        time.sleep(.1)
    raise RuntimeError(f"Socket did not become ready: {path}")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--vnc-display", type=int, default=5)
    parser.add_argument("--gib", type=int, default=512)
    parser.add_argument("--library-base", type=Path)
    args = parser.parse_args()
    if not 64 <= args.gib <= 4096:
        parser.error("--gib must be between 64 and 4096")
    workspace = args.workspace.resolve()
    if workspace.exists():
        raise RuntimeError("Temporary download VM workspace already exists")
    workspace.mkdir(mode=0o700)
    state = workspace / "tpm"
    state.mkdir(mode=0o700)
    vars_file = workspace / "ovmf-vars.fd"
    shutil.copyfile("/usr/share/OVMF/OVMF_VARS_4M.ms.fd", vars_file)
    overlay = workspace / "system.qcow2"
    data = workspace / "library.qcow2"
    subprocess.run(["qemu-img", "create", "-f", "qcow2", "-F", "qcow2",
                    "-b", str(GOLDEN), str(overlay)], check=True)
    if args.library_base is None:
        subprocess.run(["qemu-img", "create", "-f", "qcow2", str(data),
                        f"{args.gib}G"], check=True)
    else:
        library_base = args.library_base.resolve(strict=True)
        if not library_base.is_file() or library_base.is_symlink():
            raise RuntimeError("Expected a regular library base image")
        subprocess.run(
            ["qemu-img", "create", "-f", "qcow2", "-F", "qcow2",
             "-b", str(library_base), str(data), f"{args.gib}G"],
            check=True)
        (workspace / "library-base.txt").write_text(str(library_base) + "\n")
    tpm_socket = workspace / "tpm.sock"
    qmp = workspace / "qmp.sock"
    libraries = TPM / "usr/lib/x86_64-linux-gnu"
    env = {**os.environ, "LD_LIBRARY_PATH": f"{libraries}:{libraries / 'swtpm'}"}
    tpm_log = (workspace / "tpm.log").open("wb")
    tpm = subprocess.Popen(
        [str(TPM / "usr/bin/swtpm"), "socket", "--tpm2",
         "--tpmstate", f"dir={state}", "--ctrl",
         f"type=unixio,path={tpm_socket}"],
        env=env, stdin=subprocess.DEVNULL, stdout=tpm_log,
        stderr=subprocess.STDOUT, start_new_session=True)
    qemu = None
    try:
        wait_socket(tpm_socket, tpm)
        (workspace / "tpm.pid").write_text(str(tpm.pid) + "\n")
        qemu = subprocess.Popen([
            "qemu-system-x86_64", "-name", "pcg-steam-download",
            "-uuid", str(uuid4()), "-machine", "q35,accel=kvm,smm=on",
            "-global", "driver=cfi.pflash01,property=secure,value=on",
            "-cpu", "host,hv-time=on,hv-vpindex=on,hv-synic=on,hv-stimer=on",
            "-m", "8192", "-smp", "8,sockets=1,cores=8,threads=1",
            "-no-user-config", "-nodefaults",
            "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={OVMF}",
            "-drive", f"if=pflash,format=raw,unit=1,file={vars_file}",
            "-chardev", f"socket,id=chrtpm,path={tpm_socket}",
            "-tpmdev", "emulator,id=tpm0,chardev=chrtpm",
            "-device", "tpm-crb,tpmdev=tpm0",
            "-drive", f"if=none,id=system,format=qcow2,cache=none,file={overlay}",
            "-device", "ide-hd,drive=system,bus=ide.0,bootindex=0",
            "-drive", f"if=none,id=library,format=qcow2,cache=none,file={data}",
            "-device", "ide-hd,drive=library,bus=ide.1",
            "-device", "VGA", "-device", "qemu-xhci,id=usb",
            "-device", "usb-tablet,bus=usb.0",
            "-chardev", f"socket,id=qga,path={workspace / 'agent.sock'},server=on,wait=off",
            "-device", "virtio-serial-pci",
            "-device", "virtserialport,chardev=qga,name=org.qemu.guest_agent.0",
            "-netdev", "user,id=net0,ipv6=off",
            "-device", "virtio-net-pci,netdev=net0",
            "-vnc", f"127.0.0.1:{args.vnc_display}",
            "-qmp", f"unix:{qmp},server=on,wait=off",
            "-display", "none",
        ], stdin=subprocess.DEVNULL, stdout=(workspace / "qemu.log").open("wb"),
            stderr=subprocess.STDOUT, start_new_session=True)
        wait_socket(qmp, qemu)
        (workspace / "qemu.pid").write_text(str(qemu.pid) + "\n")
        print(json.dumps({"workspace": str(workspace), "pid": qemu.pid,
                          "tpm_pid": tpm.pid, "vnc_display": args.vnc_display,
                          "qmp": str(qmp), "library": str(data),
                          "library_base": str(args.library_base.resolve())
                          if args.library_base is not None else None}))
    except BaseException:
        if qemu is not None and qemu.poll() is None:
            qemu.terminate()
            qemu.wait(timeout=10)
        if tpm.poll() is None:
            tpm.terminate()
            tpm.wait(timeout=10)
        raise


if __name__ == "__main__":
    main()
