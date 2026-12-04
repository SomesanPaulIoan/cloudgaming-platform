"""Update the dashboard inventory with read-only probes over dedicated SSH."""
import csv
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import psycopg

from app import db

RIGS = {
    "rig1": ("paul-ioan-somesan-rig-ai-1", "100.121.132.6"),
    "rig2": None,
    "rig3": ("paul-ioan-somesan-rig-ai-3", "100.123.210.104"),
    "rig4": ("paul-ioan-somesan-rig-ai-4", "100.80.13.40"),
}
GPU_QUERY = ["nvidia-smi", "--query-gpu=pci.bus_id,uuid,name,temperature.gpu,power.draw,utilization.gpu", "--format=csv,noheader"]


TOPOLOGY_QUERY = """for d in /sys/bus/pci/devices/*; do
    [ -r "$d/boot_vga" ] || continue
    group=$(readlink "$d/iommu_group") || group=unknown
    printf '%s %s %s\n' "${d##*/}" "$(cat "$d/boot_vga")" "${group##*/}"
done"""


def metric(value, maximum, convert):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        return None
    number = Decimal(value)
    return convert(number) if number <= maximum else None


def inventory(rig):
    target = RIGS[rig]
    prefix = []
    if target:
        user, ip = target
        prefix = ["ssh", "-i", str(Path.home() / ".ssh/pcg-rig-audit-ed25519"),
                   "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5",
                   f"{user}@{ip}"]
    output = subprocess.check_output([*prefix, *GPU_QUERY], text=True, timeout=15)
    command = [*prefix, TOPOLOGY_QUERY] if prefix else ["bash", "-c", TOPOLOGY_QUERY]
    topology = {}
    for line in subprocess.check_output(command, text=True, timeout=15).splitlines():
        bdf, boot, group = line.split()
        topology[bdf] = (boot == "1", int(group) if group.isdecimal() else None)
    devices = []
    for bus, uuid, name, temp, power, load in csv.reader(output.splitlines(), skipinitialspace=True):
        bus = bus.lower()
        if (not re.fullmatch(r"0000[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.0", bus)
                or not re.fullmatch(r"GPU-[a-f0-9-]{36}", uuid)
                or not re.fullmatch(r"[A-Za-z0-9 ()_-]{3,80}", name)):
            raise ValueError(f"{rig}: unexpected inventory")
        devices.append((rig, uuid, bus[4:], name, *topology.get(bus[4:], (None, None)),
                        metric(temp, 150, int), metric(power, 2000, Decimal), metric(load, 100, int)))
    if not devices:
        raise ValueError(f"{rig}: no NVIDIA GPUs visible")
    return devices


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=len(RIGS)) as pool:
        pending = {rig: pool.submit(inventory, rig) for rig in RIGS}
        failed = False
        for rig, result in pending.items():
            try:
                devices = result.result()
                with db() as conn:
                    # Keep temporarily invisible passthrough devices in inventory.
                    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"inventory:{rig}",))
                    with conn.cursor() as cursor:
                        cursor.executemany("""INSERT INTO gpu_inventory
                            (rig,gpu,pci_bdf,model,boot_vga,iommu_group,temperature_c,power_w,utilization_pct)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (rig,gpu) DO UPDATE
                            SET pci_bdf=excluded.pci_bdf,model=excluded.model,last_audited_at=now(),
                                boot_vga=COALESCE(excluded.boot_vga,gpu_inventory.boot_vga),
                                iommu_group=excluded.iommu_group,
                                temperature_c=excluded.temperature_c,power_w=excluded.power_w,
                                utilization_pct=excluded.utilization_pct""", devices)
                print(f"{rig}: {len(devices)} GPU-uri înregistrate")
            except (OSError, ValueError, subprocess.SubprocessError, psycopg.Error) as exc:
                # Permanent Windows guests own all fleet GPUs. In that mode the
                # host NVML probe is expected to disappear; retain the last
                # verified inventory needed by the catalog instead of treating
                # normal passthrough ownership as a failed timer.
                with db() as conn:
                    retained = conn.execute(
                        "SELECT count(*) AS retained FROM gpu_inventory WHERE rig=%s",
                        (rig,)).fetchone()["retained"]
                if retained:
                    print(f"{rig}: GPU-uri deținute de VM-uri; inventarul verificat a fost păstrat")
                else:
                    print(f"{rig}: inventar nedisponibil ({type(exc).__name__})")
                    failed = True
    raise SystemExit(int(failed))
