"""Read-only local GPU inventory. Deliberately supplies no allocation authority."""
import csv
import shutil
import subprocess
from pathlib import Path


def sample(directory):
    fields = ("uuid", "pci.bus_id", "name", "temperature.gpu", "utilization.gpu",
              "memory.used", "memory.total", "power.draw")
    result = subprocess.run(
        ["/usr/bin/nvidia-smi", "--query-gpu=" + ",".join(fields),
         "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, check=True
    )
    processes = subprocess.run(
        ["/usr/bin/nvidia-smi", "--query-compute-apps=gpu_uuid",
         "--format=csv,noheader"], capture_output=True, text=True, timeout=5, check=True
    )
    used = set(processes.stdout.splitlines())
    gpus = []
    for row in csv.reader(result.stdout.splitlines(), skipinitialspace=True):
        gpu = dict(zip(fields, row, strict=True))
        bdf = gpu["pci.bus_id"][4:].lower()
        device = Path("/sys/bus/pci/devices") / bdf
        gpu.update(bdf=bdf, state="UNKNOWN", compute_active=gpu["uuid"] in used,
                   driver=device.joinpath("driver").resolve().name,
                   exclusive=False, eligible=False, healthy=False)
        gpus.append(gpu)
    disk = shutil.disk_usage(directory)
    mem = next(line for line in Path("/proc/meminfo").read_text().splitlines()
               if line.startswith("MemAvailable:"))
    return {"online": True, "execution_enabled": False, "gpus": gpus,
            "disk_total": disk.total, "disk_free": disk.free,
            "ram_free": int(mem.split()[1]) * 1024}
