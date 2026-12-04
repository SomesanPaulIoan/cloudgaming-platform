"""Admission policy for authenticated rig observations."""

def choose(rigs, busy, *, ram=16 * 2**30, vcpus=4, disk=250_000_000_000):
    for rig in rigs:
        if not rig.get("online") or not rig.get("execution_enabled"):
            continue
        if rig["ram_free"] < ram or rig["cpu_free"] < vcpus:
            continue
        # Keep a full growth reservation for each active overlay.
        if rig["disk_free"] - rig["reserved_disk"] - disk < rig["disk_total"] * 20 // 100:
            continue
        for gpu in rig["gpus"]:
            if (rig["id"], gpu["uuid"]) in busy:
                continue
            if not all(gpu.get(key) for key in ("exclusive", "eligible", "healthy")):
                continue
            if gpu["state"] == "AVAILABLE" or (
                gpu["state"] == "MINING" and gpu.get("independent_miner")
            ):
                return rig["id"], gpu["uuid"]
    return None
