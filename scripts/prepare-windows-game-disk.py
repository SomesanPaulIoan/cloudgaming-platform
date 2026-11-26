"""Create one capacity-checked copy-on-write game disk for the Rig 2 pilot."""
import argparse
import json
from pathlib import Path
from runpy import run_path
import shutil
import subprocess

GIB = 1024 ** 3


def plan(workspace, gib):
    if not 1 <= gib <= 700:
        raise ValueError("Unexpected game disk size")
    disk = workspace / "windows.qcow2"
    free = shutil.disk_usage(workspace)
    operating_system_growth = max(0, 100 * GIB - disk.stat().st_blocks * 512)
    measured = subprocess.check_output(["qemu-img", "measure", "--output=json", "-O", "qcow2",
                                        "--size", str(gib * GIB)], text=True, timeout=10)
    full = json.loads(measured)["fully-allocated"]
    available = free.free - free.total // 5 - operating_system_growth
    if full > available:
        raise RuntimeError(f"Disk needs {full / GIB:.2f} GiB. Safe room is {available / GIB:.2f} GiB.")
    return full


def create(workspace, gib):
    plan(workspace, gib)
    directory = workspace / "game-library"
    directory.mkdir(mode=0o700)
    base = directory / "base-empty-v1.qcow2"
    overlay = directory / "seat01-preparation.qcow2"
    subprocess.run(["qemu-img","create","-f","qcow2",str(base),str(gib * GIB)], check=True, timeout=15)
    base.chmod(0o400)
    subprocess.run(["qemu-img","create","-f","qcow2","-F","qcow2","-b",str(base),str(overlay)], check=True, timeout=15)
    overlay.chmod(0o600)
    return overlay


def attach(workspace):
    path = workspace / "game-library/seat01-preparation.qcow2"
    if not path.is_file() or path.is_symlink():
        raise RuntimeError("Expected the dedicated game overlay")
    call = run_path(str(Path(__file__).with_name("boot-windows-qa-installer.py")))["qmp_command"]
    address = Path((workspace / "qmp-path").read_text().strip())
    call(address, "blockdev-add", {"driver":"qcow2","node-name":"qa-games",
        "file":{"driver":"file","filename":str(path)}})
    try:
        call(address, "device_add", {"driver":"usb-storage","id":"qa-game-disk",
                                     "drive":"qa-games","bus":"pcg-usb.0","serial":"PCGQAGAMES01"})
    except Exception:
        call(address, "blockdev-del", {"node-name":"qa-games"})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("gib", type=int, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--create", action="store_true")
    mode.add_argument("--attach", action="store_true")
    args = parser.parse_args()
    root = args.workspace.resolve(strict=True)
    if args.attach:
        attach(root)
    elif args.gib is None:
        parser.error("Specify the disk size in GiB")
    else:
        print(create(root,args.gib) if args.create else f"Requires {plan(root,args.gib) / GIB:.2f} GiB")
