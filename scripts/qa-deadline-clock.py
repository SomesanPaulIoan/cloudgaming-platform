"""Measure deadline wakeups from a pinned CPU without using the GPU."""
import argparse
import os
import time


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("cpu", type=int)
parser.add_argument("seconds", type=int)
parser.add_argument("--late-only", action="store_true")
args = parser.parse_args()
if not 1 <= args.seconds <= (650 if args.late_only else 600):
    parser.error("invalid measurement duration")
os.sched_setaffinity(0, {args.cpu})
interval = 1_000_000_000 // 60
deadline = time.monotonic_ns() + interval
samples = []
print("deadline_ns,actual_ns", flush=True)
for _ in range(args.seconds * 60):
    remaining = deadline - time.monotonic_ns()
    if remaining > 0:
        time.sleep(remaining / 1e9)
    actual = time.monotonic_ns()
    if args.late_only:
        if actual - deadline >= 20_000_000:
            print(f"{deadline},{actual}", flush=True)
    else:
        samples.append((deadline, actual))
    deadline = max(deadline + interval, actual + 1)
for target, observed in samples:
    print(f"{target},{observed}")
