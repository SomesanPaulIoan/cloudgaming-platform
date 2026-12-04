"""Read-only Rig 4 host counter sampler for a disposable VM."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import UUID


session = str(UUID(sys.argv[1]))
duration = int(sys.argv[2])
if not 1 <= duration <= 1800:
    raise SystemExit("Invalid sample duration")
rig = sys.argv[3] if len(sys.argv) > 3 else "rig4"
stat_root = Path(f"/sys/class/net/{'eno1' if rig == 'rig2' else 'eno2'}/statistics")
network_counters = ("rx_bytes", "tx_bytes", "rx_dropped", "tx_dropped", "rx_missed_errors",
                    "rx_fifo_errors", "tx_fifo_errors")


def udp_counters():
    fields = ("InErrors", "RcvbufErrors", "SndbufErrors")
    lines = [line.split()[1:] for line in Path("/proc/net/snmp").read_text().splitlines()
             if line.startswith("Udp:")]
    counters = dict(zip(lines[0], map(int, lines[1])))
    return {field: counters[field] for field in fields}


def qmp_cpus():
    path = Path("/var/lib/pcg-vm") / session / "qemu/qmp.sock"
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(2)
        connection.connect(str(path))
        with connection.makefile("rwb") as wire:
            json.loads(wire.readline())
            def command(name):
                wire.write(json.dumps({"execute": name}).encode() + b"\n")
                wire.flush()
                while True:
                    response = json.loads(wire.readline())
                    if "return" in response:
                        return response["return"]
                    if "error" in response:
                        raise ValueError(response["error"])
            command("qmp_capabilities")
            if command("query-uuid")["UUID"] != session:
                raise ValueError("Scoped QMP identity mismatch")
            return [int(row["thread-id"]) for row in command("query-cpus-fast")]


thread_ids = []


def session_tasks():
    global thread_ids
    try:
        if not thread_ids:
            thread_ids = qmp_cpus()
        threads = {}
        for tid in thread_ids:
            run, wait, periods = map(int, Path(f"/proc/{tid}/schedstat").read_text().split())
            threads[str(tid)] = {"runNs": run, "waitNs": wait, "slices": periods}
        return threads
    except OSError:
        thread_ids = []
        return None


def shaped_counters():
    try:
        result = subprocess.run(("ip", "netns", "exec", "pcg-staging-" + session,
                                 "tc", "-j", "-s", "qdisc", "show"),
                                capture_output=True, text=True, check=True, timeout=2)
    except (subprocess.SubprocessError, OSError):
        return {}
    return {row["dev"]: {key: row.get(key) for key in ("packets", "drops", "backlog", "qlen")}
            for row in json.loads(result.stdout) if row["kind"] == "netem"}



deadline = time.monotonic() + duration
seen_guest = False
missing = 0
iteration = 0
while time.monotonic() < deadline:
    tasks = session_tasks()
    seen_guest |= bool(tasks)
    missing = 0 if tasks else missing + 1
    if seen_guest and missing > 5:
        break
    print(json.dumps({
        "at": time.time(),
        "interface": {key: int((stat_root / key).read_text()) for key in network_counters},
        "udp": udp_counters(),
        "cpuPressure": Path("/proc/pressure/cpu").read_text().splitlines()[0],
        "qemuVcpuThreads": tasks,
        "shaping": shaped_counters() if tasks and iteration % 5 == 0 else {},
    }), flush=True)
    iteration += 1
    time.sleep(1)
