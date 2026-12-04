"""Summarize the direct SDK benchmark without hiding long-tail samples."""
import argparse
import csv
import json
import math
from pathlib import Path


def read_rows(path):
    with path.open() as source:
        return [{name: int(value) for name, value in row.items()} for row in csv.DictReader(source)]


def summarize(path):
    rows = read_rows(path)
    if not rows or any(row["frame"] != index for index, row in enumerate(rows)):
        raise ValueError(f"{path}: incomplete or unordered frame records")
    metrics = {}
    for field in ("wake_ns", "submit_ns", "lock_ns", "output_gap_ns", "submit_cpu_ns", "lock_cpu_ns"):
        measured = rows[1:] if field == "output_gap_ns" else rows
        values = sorted(row[field] for row in measured)
        metrics[field.removesuffix("_ns") + "_ms"] = {
            **{f"p{rank}": round(values[math.ceil(len(values) * rank / 100) - 1] / 1e6, 3)
               for rank in (50, 95, 99, 99.9, 100)},
            "atLeast100": sum(value >= 100_000_000 for value in values),
            "atLeast200": sum(value >= 200_000_000 for value in values),
        }
    longest = max(rows, key=lambda row: row["lock_ns"])
    return {"frames": len(rows), "duration_s": round(sum(row["output_gap_ns"] for row in rows) / 1e9, 3),
            "metrics": metrics, "longestLockFrame": longest}


def correlate(encoder, cpu_paths):
    threshold = 100_000_000
    cpu_windows = [[(row["deadline_ns"], row["actual_ns"]) for row in read_rows(path)
                    if row["actual_ns"] - row["deadline_ns"] >= threshold] for path in cpu_paths]
    shared = [(max(a, c), min(b, d)) for a, b in cpu_windows[0] for c, d in cpu_windows[1]
              if max(a, c) < min(b, d)]
    rows = read_rows(encoder)
    stalls = [row for row in rows if row["output_gap_ns"] >= threshold]
    overlap = []
    for row in stalls:
        # The few clock/getrusage instructions between submit and lock are omitted.
        end = row["start_ns"] + row["submit_ns"] + row["lock_ns"]
        start = end - row["output_gap_ns"]
        if any(left < end and right > start for left, right in shared):
            overlap.append(row["frame"])
    return {"cpuOver100ms": [len(windows) for windows in cpu_windows],
            "sharedCpuWindows": len(shared), "outputStallsOver100ms": len(stalls),
            "outputStallFramesOverlappingBothCpus": overlap}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, nargs="+")
    parser.add_argument("--correlate", type=Path, nargs=3, metavar=("ENCODER", "CPU_A", "CPU_B"))
    args = parser.parse_args()
    result = {str(path): summarize(path) for path in args.csv}
    if args.correlate:
        encoder, *cpu_paths = args.correlate
        result["correlation"] = correlate(encoder, cpu_paths)
    print(json.dumps(result, indent=2))
