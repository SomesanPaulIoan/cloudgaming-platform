"""Conservative physical storage admission and read-only QCOW accounting."""
import json
import os
from pathlib import Path
import shutil
import subprocess

GIB = 1024**3
# Reserve space for images, recovery, and QCOW metadata independently of data.
AUXILIARY_BYTES = 16 * GIB
WINDOWS_MIN_HOST_RESERVE = 128 * GIB


def host_reserve(total, *, windows):
    if windows:
        return max(WINDOWS_MIN_HOST_RESERVE, total // 10)
    return total // 5


def guard_rig(*, ubuntu_pilot=False):
    """Keep generic staging mutations off Rig 3 outside its authorized Ubuntu pilot."""
    approved_windows = Path("/var/lib/pcg-windows-catalog/WINDOWS_WARM_ENABLED").is_file()
    if (not ubuntu_pilot and not approved_windows
            and os.uname().nodename.split(".")[0] == "paul-ioan-somesan-rig-ai-3"):
        raise RuntimeError("Rig 3 is protected: staging mutations are disabled")


def qcow_measure(size, qemu_img="qemu-img"):
    return json.loads(subprocess.run(
        [qemu_img, "measure", "--output=json", "-O", "qcow2", "--size", str(size)],
        capture_output=True, check=True, timeout=10).stdout)["fully-allocated"]


def storage_report(workspace, requests, *, golden=None):
    workspace = Path(workspace).resolve(strict=True)
    disk = shutil.disk_usage(workspace)
    growth = 0
    actual = 0
    ceilings = 0
    virtual = 0
    overlays = []
    requests = tuple(requests)
    windows_only = bool(requests) and all(request.guest == "windows11" for request in requests)
    for request in requests:
        image = workspace / str(request.session) / "session.qcow2"
        allocated = 0
        if image.is_symlink():
            raise RuntimeError("Unexpected overlay symlink")
        if image.exists():
            if image.is_symlink() or not image.is_file():
                raise RuntimeError("Unexpected overlay")
            allocated = image.stat().st_blocks * 512
        actual += allocated
        ceiling = qcow_measure(request.storage_bytes)
        virtual += request.storage_bytes
        ceilings += ceiling
        growth += max(0, ceiling - allocated)
        overlays.append({"session": str(request.session), "virtual_bytes": request.storage_bytes,
                         "allocated_bytes": allocated, "maximum_bytes": ceiling,
                         "warning": allocated >= ceiling * 0.8})
    host_floor = host_reserve(disk.total, windows=windows_only)
    reserve = host_floor + AUXILIARY_BYTES
    headroom = disk.free - reserve - growth
    golden_allocated = Path(golden).stat().st_blocks * 512 if golden is not None else None
    status = "blocked" if headroom < 0 else "warning" if headroom < AUXILIARY_BYTES else "ok"
    return {"virtual_bytes": virtual, "allocated_bytes": actual, "maximum_bytes": ceilings,
            "remaining_growth_bytes": growth, "golden_allocated_bytes": golden_allocated,
            "temporary_reserve_bytes": AUXILIARY_BYTES, "host_reserve_bytes": host_floor,
            "status": status, "overlays": overlays,
            "available_bytes": disk.free, "reserve_bytes": reserve,
            "headroom_bytes": headroom}


def inspect_capacity(workspace, requests):
    report = storage_report(workspace, requests)
    if report["headroom_bytes"] < 0:
        raise RuntimeError("Insufficient physical space for VM overlays and host reserve")
    return report


def attach_readonly_library(root, path):
    """Attach a standalone immutable QCOW2; the caller verifies Windows filesystem compatibility."""
    from xml.etree import ElementTree as ET

    path = Path(path).resolve(strict=True)
    if not path.is_file() or path.stat().st_mode & 0o222:
        raise ValueError("Library image must be a read-only regular file")
    info = json.loads(subprocess.run(
        ["qemu-img", "info", "--output=json", str(path)],
        capture_output=True, check=True, timeout=20).stdout)
    if info["format"] != "qcow2" or info.get("backing-filename"):
        raise ValueError("Expected a standalone QCOW2 library")
    disk = ET.SubElement(root.find("devices"), "disk", type="file", device="disk")
    ET.SubElement(disk, "driver", name="qemu", type="qcow2")
    ET.SubElement(disk, "source", file=str(path))
    ET.SubElement(disk, "target", dev="vdb", bus="virtio")
    ET.SubElement(disk, "readonly")


if __name__ == "__main__":
    import argparse
    import sqlite3

    from multi_vm_leases import LocalLeases

    parser = argparse.ArgumentParser(description="Read Windows staging storage counters")
    parser.add_argument("workspace", type=Path)
    parser.add_argument("registry", type=Path)
    parser.add_argument("--golden", type=Path)
    args = parser.parse_args()
    connection = sqlite3.connect(args.registry.resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute("SELECT request FROM leases WHERE state <> 'released'").fetchall()
    finally:
        connection.close()
    report = storage_report(args.workspace, [LocalLeases.decode(row[0]) for row in rows], golden=args.golden)
    print(json.dumps(report, indent=2))
    raise SystemExit({"ok": 0, "warning": 1, "blocked": 2}[report["status"]])
