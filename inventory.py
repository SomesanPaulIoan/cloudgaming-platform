"""Read-only local GPU inventory. Deliberately supplies no allocation authority."""
import csv
import os
import re
import shutil
import subprocess
from pathlib import Path

from staging_topology import RIG_SLOTS


def _telemetry(command):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(command, 1, stdout="")


def sample(directory, *, sysfs=Path("/sys/bus/pci/devices")):
    fields = ("uuid", "pci.bus_id", "name", "temperature.gpu", "utilization.gpu",
              "memory.used", "memory.total", "power.draw")
    result = _telemetry(
        ["/usr/bin/nvidia-smi", "--query-gpu=" + ",".join(fields),
         "--format=csv,noheader,nounits"]
    )
    processes = _telemetry(
        ["/usr/bin/nvidia-smi", "--query-compute-apps=gpu_uuid",
         "--format=csv,noheader"]
    )
    used = set(processes.stdout.splitlines())
    gpus = []
    host = os.uname().nodename.partition(".")[0]
    local_slots = RIG_SLOTS.get("rig" + host.removeprefix("paul-ioan-somesan-rig-ai-"), {})
    telemetry_complete = result.returncode == 0 and processes.returncode == 0
    for row in csv.reader(result.stdout.splitlines(), skipinitialspace=True):
        if (len(row) != len(fields) or not re.fullmatch(r"GPU-[0-9a-fA-F-]{36}", row[0])
                or not re.fullmatch(r"0000[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]", row[1])):
            telemetry_complete = False
            continue
        gpu = dict(zip(fields, row, strict=True))
        bdf = gpu["pci.bus_id"][4:].lower()
        device = sysfs / bdf
        compute = True if gpu["uuid"] in used else None if processes.returncode else False
        slot = local_slots.get(bdf)
        quarantined = slot and slot.uuid == gpu["uuid"] and slot.quarantine_reason
        gpu.update(bdf=bdf, state="QUARANTINED" if quarantined else "UNKNOWN", compute_active=compute,
                   driver=device.joinpath("driver").resolve().name,
                   exclusive=False, eligible=False, healthy=False)
        gpus.append(gpu)
    observed = {gpu["bdf"] for gpu in gpus}
    unobserved = []
    for device in sorted(sysfs.iterdir()):
        if device.name in observed:
            continue
        try:
            vendor = (device / "vendor").read_text().strip()
            pci_class = (device / "class").read_text().strip()
        except FileNotFoundError:
            continue
        if vendor != "0x10de" or not pci_class.startswith("0x03"):
            continue
        driver = (device / "driver").resolve().name if (device / "driver").is_symlink() else None
        slot = local_slots.get(device.name)
        state = "PASSTHROUGH" if driver == "vfio-pci" else "TELEMETRY_UNAVAILABLE"
        if slot and slot.quarantine_reason:
            state = "QUARANTINED"
        unobserved.append({"bdf": device.name, "driver": driver, "eligible": False,
                           "state": state})
    disk = shutil.disk_usage(directory)
    mem = next(line for line in Path("/proc/meminfo").read_text().splitlines()
               if line.startswith("MemAvailable:"))
    return {"online": True, "execution_enabled": False, "gpus": gpus,
            "telemetry_complete": telemetry_complete and all(gpu["state"] == "PASSTHROUGH" for gpu in unobserved),
            "unobserved_gpus": unobserved,
            "disk_total": disk.total, "disk_free": disk.free,
            "ram_free": int(mem.split()[1]) * 1024}
