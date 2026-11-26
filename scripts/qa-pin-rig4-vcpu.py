"""Pin only the eight vCPU threads of an approved disposable QA VM."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
from uuid import UUID


def qmp_inventory(path):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(3)
        connection.connect(str(path))
        with connection.makefile("rwb") as wire:
            json.loads(wire.readline())

            def request(name):
                wire.write(json.dumps({"execute": name}).encode() + b"\n")
                wire.flush()
                while True:
                    message = json.loads(wire.readline())
                    if "return" in message:
                        return message["return"]
                    if "error" in message:
                        raise RuntimeError(message["error"])

            request("qmp_capabilities")
            return (request("query-uuid")["UUID"], request("query-cpus-fast"),
                    request("query-memory-size-summary")["base-memory"] // 1024**2)


def cpu_map(rows, node, allowed, placement="physical"):
    cores = {}
    for line in rows.splitlines():
        if line and not line.startswith("#"):
            cpu, core, numa = map(int, line.split(","))
            if numa == node and cpu in allowed:
                cores.setdefault(core, []).append(cpu)
    ordered = [sorted(cpus) for _, cpus in sorted(cores.items())]
    if placement == "siblings":
        return [cpu for cpus in ordered if len(cpus) == 2 for cpu in cpus]
    return [cpus[0] for cpus in ordered] + [cpu for cpus in ordered for cpu in cpus[1:]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=UUID)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--rig", choices=("rig2", "rig4"), default="rig4")
    parser.add_argument("--placement", choices=("physical", "siblings"), default="physical")
    args = parser.parse_args()
    session = str(args.session)
    path = Path("/var/lib/pcg-vm") / session / "qemu/qmp.sock"
    if not path.is_socket():
        raise RuntimeError("The QA VM QMP socket is absent")
    owner, inventory, ram_mib = qmp_inventory(path)
    if owner != session:
        raise RuntimeError("Unexpected QA VM identity")
    if args.inspect:
        print(json.dumps({"vcpus":len(inventory), "ramMiB":ram_mib}))
        return
    if len(inventory) != 8:
        raise RuntimeError("Unexpected QA VM identity or vCPU count")
    bdf = "0000:01:00.0" if args.rig == "rig2" else "0000:41:00.0"
    reported = int(Path(f"/sys/bus/pci/devices/{bdf}/numa_node").read_text())
    rows = subprocess.check_output(["lscpu", "-p=CPU,CORE,NODE"], text=True)
    host_nodes = {int(row.rsplit(",", 1)[1]) for row in rows.splitlines() if row and not row.startswith("#")}
    node = next(iter(host_nodes)) if args.rig == "rig2" and reported < 0 and len(host_nodes) == 1 else reported
    threads = [int(row["thread-id"]) for row in sorted(inventory, key=lambda item: item["cpu-index"])]
    original = {thread: os.sched_getaffinity(thread) for thread in threads}
    allowed = set.intersection(*original.values())
    if args.rig == "rig2":
        topology = [tuple(map(int, row.split(","))) for row in rows.splitlines() if row and not row.startswith("#")]
        housekeeping = {(core, numa) for cpu, core, numa in topology if cpu == 0}
        allowed.difference_update(cpu for cpu, core, numa in topology if (core, numa) in housekeeping)
    planned = cpu_map(rows, node, allowed, args.placement)[:len(threads)]
    if len(planned) != len(threads):
        raise RuntimeError("The GPU-local NUMA node cannot fit all QA vCPUs")
    applied = []
    try:
        for thread, cpu in zip(threads, planned):
            os.sched_setaffinity(thread, {cpu})
            applied.append(thread)
            if os.sched_getaffinity(thread) != {cpu}:
                raise RuntimeError("Pinning verification failed")
    except BaseException:
        for thread in applied:
            os.sched_setaffinity(thread, original[thread])
        raise
    print(json.dumps({"gpuNumaNode": reported, "hostNumaNode": node,
                      "vcpuToCpu": planned, "memoryPolicy": "unchanged"}))


if __name__ == "__main__":
    main()
