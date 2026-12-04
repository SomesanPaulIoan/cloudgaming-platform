#!/usr/bin/env python3
"""Read-only admission evidence for a full-capacity Ubuntu staging run."""
import argparse
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess

from staging_topology import RIG_SLOTS, pci_blockers
from windows_storage import AUXILIARY_BYTES, GIB, qcow_measure


def run(rig, disk_gib=64):
    slots = RIG_SLOTS[rig]
    gpu_rows = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=pci.bus_id,uuid", "--format=csv,noheader"],
        text=True, timeout=10)
    live = {f"0000:{address.strip().lower().split(':', 1)[1]}": uuid.strip()
            for address, uuid in csv.reader(gpu_rows.splitlines())}
    devices = Path("/sys/bus/pci/devices")
    blockers = {}
    for bdf, slot in slots.items():
        reasons = pci_blockers(devices, bdf, slot, can_limit_reset=True)
        if live.get(bdf) != slot.uuid:
            reasons.append("GPU UUID not confirmed by NVIDIA")
        if reasons:
            blockers[bdf] = reasons

    disk = shutil.disk_usage("/var/tmp")
    reserve = disk.total // 5 + AUXILIARY_BYTES
    overlay_limit = qcow_measure(disk_gib * GIB)
    memory = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                      if line.startswith("MemAvailable:"))) // 1024
    cpu = len(os.sched_getaffinity(0))
    cpu_capacity = cpu // 8
    ram_capacity = max(0, (memory - 16 * 1024) // (16 * 1024))
    disk_capacity = max(0, (disk.free - reserve) // overlay_limit)
    qemu = subprocess.run(["pgrep", "-x", "qemu-system-x86"], capture_output=True, timeout=5)
    return {
        "rig": rig,
        "inventory": len(slots),
        "guest_disk_gib": disk_gib,
        "pci_eligible": len(slots) - len(blockers),
        "pci_blockers": blockers,
        "qemu_idle": qemu.returncode == 1,
        "cpu_threads": cpu,
        "ram_available_mib": memory,
        "disk_free_bytes": disk.free,
        "disk_deficit_at_full_target_bytes": max(0, reserve + overlay_limit * len(slots) - disk.free),
        "capacity_ceiling_before_workload_checks": min(len(slots) - len(blockers), cpu_capacity,
                                                       ram_capacity, disk_capacity),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rig", choices=RIG_SLOTS)
    parser.add_argument("--disk-gib", type=int, choices=range(14, 65), default=64)
    args = parser.parse_args()
    expected = "paul-ioan-somesan-rig-ai-" + args.rig[-1]
    if os.uname().nodename.split(".")[0] != expected:
        parser.error("Host does not match the selected rig")
    print(json.dumps(run(args.rig, args.disk_gib), indent=2))


if __name__ == "__main__":
    main()
