"""Read-only local GTA base with disposable, per-guest QCOW2 writes."""
import json
from pathlib import Path
import subprocess

from windows_storage import qcow_measure


def inspect_base(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o222:
        raise ValueError(f"Expected immutable game image: {path}")
    info = json.loads(subprocess.check_output(
        ["qemu-img", "info", "--output=json", str(path)], timeout=20))
    if info["format"] != "qcow2" or info.get("backing-filename") or info.get("corrupt"):
        raise ValueError(f"Expected a standalone game image: {path}")
    return qcow_measure(info["virtual-size"])


def allocate_game(base, directory):
    inspect_base(base)
    target = Path(directory) / "game.qcow2"
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    subprocess.run(["qemu-img", "create", "-f", "qcow2", "-F", "qcow2",
                    "-b", str(Path(base).resolve(strict=True)), str(target)],
                   check=True, timeout=30, capture_output=True)
    return target
