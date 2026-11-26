"""Inject bounded latency spikes only into an already shaped QA VM."""
import json
from itertools import cycle
import signal
import subprocess
import sys
import time
from uuid import UUID


namespace = "pcg-staging-" + str(UUID(sys.argv[1]))
duration = int(sys.argv[2])
if not 60 <= duration <= 650:
    raise SystemExit("Invalid QA probe duration")
command = ("ip", "netns", "exec", namespace, "tc")
rows = json.loads(subprocess.check_output((*command, "-j", "qdisc", "show"), timeout=3))
roots = {row["dev"]: row["handle"] for row in rows if row["kind"] == "netem" and row.get("root")}
devices = sorted(roots)
if len(devices) != 2 or "uplink0" not in devices or not any(dev.startswith("pe") for dev in devices):
    raise SystemExit("Expected the two owned QA egress interfaces")
flags = set(sys.argv[3:])
if len(flags) != len(sys.argv[3:]) or flags - {"rate-1gbit", "mac-spikes", "capacity-step", "client-tail"}:
    raise SystemExit("Unknown QA packet ordering")
ordered = "rate-1gbit" in flags
capacity_step = "capacity-step" in flags
if (capacity_step and "client-tail" in flags) or (flags & {"capacity-step", "client-tail"} and not ordered):
    raise SystemExit("Select one ordered QA trial")
baseline = ("delay", "8.5ms", "4ms", "distribution", "normal", "loss", "0.1%")
if ordered:
    # At this rate serialization preserves order without binding the tested media bitrate.
    baseline += ("rate", "1gbit")


def apply(delay, *, reduced=False, jitter=None):
    for dev in devices:
        opts = ("delay", delay, jitter or baseline[2], *baseline[3:])
        if reduced and dev == "uplink0":
            opts = (*opts[:-1], "12mbit", "limit", "90")
        elif capacity_step and dev == "uplink0":
            opts = (*opts, "limit", "1000")
        subprocess.run((*command, "qdisc", "change", "dev", dev, "root", "netem", *opts),
                       timeout=3, check=True)
    print(json.dumps({"at": time.time(), "directionDelay": delay,
                      "uplinkLimitMbps": 12 if reduced else None}), flush=True)


def interrupted(_signum, _frame):
    raise SystemExit(0)


for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    signal.signal(signum, interrupted)
if ordered:
    fifo = bool(flags & {"capacity-step", "client-tail"})
    if fifo:
        for dev, handle in roots.items():
            if not handle.endswith(":"):
                raise SystemExit("Unexpected QA netem handle")
            limit = "90" if capacity_step and dev == "uplink0" else "1000"
            subprocess.run((*command, "qdisc", "replace", "dev", dev, "parent", handle + "1",
                            "pfifo", "limit", limit), timeout=3, check=True)
    apply(baseline[1])
    print(json.dumps({"at": time.time(), "packetOrdering": "pfifo" if fifo else "rate-1gbit"}), flush=True)
deadline = time.monotonic() + duration
if "client-tail" in flags:
    # Leave room for FIFO head-of-line delay in the nominal 15–20 ms RTT band.
    profiles = (("6.5ms", "2ms", 35), ("29ms", "4ms", 6), ("46ms", "4ms", 3),
                ("56ms", "4ms", 2), ("64ms", "4ms", 0.7), ("77ms", "4ms", 1.3))
    try:
        for delay, jitter, seconds in cycle(profiles):
            if time.monotonic() + seconds > deadline:
                break
            apply(delay, jitter=jitter)
            time.sleep(seconds)
    finally:
        apply(baseline[1])
    raise SystemExit
if capacity_step:
    while time.monotonic() + 48 <= deadline:
        time.sleep(30)
        try:
            apply(baseline[1], reduced=True)
            time.sleep(18)
        finally:
            apply(baseline[1])
    raise SystemExit
spike = 0
while time.monotonic() + 32 <= deadline:
    time.sleep(30)
    try:
        delay = "78ms" if "mac-spikes" in flags and spike % 2 else "60ms"
        apply(delay)
        spike += 1
        time.sleep(2)
    finally:
        apply(baseline[1])
