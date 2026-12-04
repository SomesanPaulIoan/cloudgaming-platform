"""Sample one GTA QA process and its threads without reading arguments or files."""
import argparse
import json
from pathlib import Path
import time


def task_samples(tasks):
    result = {}
    for thread in tasks.iterdir():
        try:
            runtime, waiting, switches = map(int, (thread / "schedstat").read_text().split())
            result[thread.name] = (runtime, waiting, switches)
        except (OSError, ValueError):
            continue
    return result


def number_fields(path, wanted):
    return {key: int(value) for row in path.read_text().splitlines()
            if ":" in row and (partition := row.split(":", 1))[0] in wanted
            for key, value in [partition]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("seconds", type=int)
    args = parser.parse_args()
    if not 10 <= args.seconds <= 620:
        parser.error("Duration must be 10–620 seconds")
    if not (Path("/run/browser-seed/qa-direct-port").is_file()
            and Path("/dev/shm/pcg-gta-native").is_dir()):
        parser.error("A native-diagnostics GTA QA guest is required")
    process = Path("/proc") / str(args.pid)
    if (process / "comm").read_text().strip().lower() not in {"gta5", "gta5.exe"}:
        parser.error("Expected GTA Legacy process")
    identity = (process / "stat").read_text().rsplit(") ", 1)[1].split()[19]
    schedstats = Path("/proc/sys/kernel/sched_schedstats")
    queue_stats = schedstats.is_file() and schedstats.read_text().strip() == "1"
    deadline = time.monotonic() + args.seconds
    previous = task_samples(process / "task")
    while time.monotonic() < deadline:
        time.sleep(.1)
        try:
            if (process / "stat").read_text().rsplit(") ", 1)[1].split()[19] != identity:
                break
            current = task_samples(process / "task")
            io = number_fields(process / "io", {"read_bytes", "write_bytes", "cancelled_write_bytes"})
        except FileNotFoundError:
            break
        stable = current.keys() & previous.keys()
        wait = (max((current[key][1] - previous[key][1] for key in stable
                     if current[key][1] >= previous[key][1]), default=None) if queue_stats else None)
        cpu = max((current[key][0] - previous[key][0] for key in stable), default=None)
        print(json.dumps({"atNs": time.time_ns(), "monoNs": time.monotonic_ns(),
                          "maxThreadRunNs": cpu, "maxThreadRunQueueNs": wait,
                          "observedThreads": len(current), "ioBytes": io}), flush=True)
        previous = current


if __name__ == "__main__":
    main()
