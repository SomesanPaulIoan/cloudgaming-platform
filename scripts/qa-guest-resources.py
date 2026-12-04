"""Sample only the disposable QA guest. Captures usage, never process arguments."""
import json
from pathlib import Path
import subprocess
import sys
import time

if not (Path("/run/browser-seed/qa-direct-port").is_file() or Path("/run/pcg-qa-native").is_file()):
    raise SystemExit("Expected a QA guest")
seconds = int(sys.argv[1])
if seconds not in (120, 620):
    raise SystemExit("Unexpected measurement window")
deadline = time.monotonic() + seconds
previous_processes = {}
previous_cpu = None
previous_cores = {}
previous_disks = {}

with Path("/tmp/pcg-qa-resources.jsonl").open("x") as output:
    while time.monotonic() < deadline:
        cpu_lines = [line.split() for line in Path("/proc/stat").read_text().splitlines()
                     if line.startswith("cpu")]
        cpu = list(map(int, cpu_lines[0][1:]))
        cores = {fields[0]: list(map(int, fields[1:9])) for fields in cpu_lines[1:]}
        core_busy = []
        for name, current in cores.items():
            before = previous_cores.get(name)
            elapsed = sum(current) - sum(before) if before else 0
            idle = current[3] + current[4] - before[3] - before[4] if before else 0
            core_busy.append(round(100 * (elapsed-idle) / elapsed, 1) if elapsed > 0 else None)
        previous_cores = cores
        disk_times, disks = {}, {}
        for line in Path("/proc/diskstats").read_text().splitlines():
            fields = line.split()
            name = fields[2]
            if not (Path("/sys/block") / name).is_dir() or name.startswith(("loop", "ram", "sr")):
                continue
            counters = tuple(int(fields[i]) for i in (3, 6, 7, 10))
            disks[name] = counters
            before = previous_disks.get(name)
            if before:
                reads, read_ms, writes, write_ms = (a-b for a,b in zip(counters,before))
                disk_times[name] = [round(read_ms/reads,2) if reads > 0 else None,
                                    round(write_ms/writes,2) if writes > 0 else None]
        previous_disks = disks
        processes, leaders = {}, []
        total = sum(b-a for a,b in zip(previous_cpu[:8],cpu[:8])) if previous_cpu else 0
        for proc in Path("/proc").iterdir():
            if not proc.name.isdecimal():
                continue
            try:
                prefix, raw = (proc/"stat").read_text().rsplit(") ",1)
                fields = raw.split()
                key = proc.name, fields[19]
                used = int(fields[11]) + int(fields[12])
            except (OSError, ValueError, IndexError):
                continue
            processes[key] = used
            if total > 0 and key in previous_processes and used > previous_processes[key]:
                leaders.append((used-previous_processes[key], prefix.partition("(")[2][:32]))
        previous_processes, previous_cpu = processes, cpu
        memory = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            if key in ("MemTotal", "MemAvailable"):
                memory[key] = int(value.split()[0])
        gpu_state = None
        try:
            gpu = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=utilization.gpu,utilization.encoder,memory.used,"
                 "pstate,clocks.gr,clocks.mem,pcie.link.gen.current,pcie.link.width.current",
                 "--format=csv,noheader,nounits"], timeout=2, text=True).strip()
            fields = [field.strip() for field in gpu.split(",")]
            values = [int(number) for number in fields[:3]]
            gpu_state = dict(zip(("pstate", "graphicsMHz", "memoryMHz", "pcieGen", "pcieWidth"), fields[3:]))
        except (OSError, ValueError, subprocess.SubprocessError):
            values = None
        hot = [(name,round(100*ticks/total,2)) for ticks,name in sorted(leaders,reverse=True)[:3]] if total else []
        output.write(json.dumps({"at": time.time(), "monotonicNs": time.monotonic_ns(),
                                 "cpuTicks": cpu, "cpuCoreBusyPct": core_busy, "diskReadWriteAwaitMs": disk_times,
                                 "cpuLeaders": hot,
                                 "memKiB": memory, "gpuPctEncPctVramMiB": values,
                                 "gpuState": gpu_state}) + "\n")
        output.flush()
        time.sleep(5)
