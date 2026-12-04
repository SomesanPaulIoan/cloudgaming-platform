#!/usr/bin/env python3
"""Summarize three contiguous browser exports from one controlled QA scene."""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path


METRICS = (
    "rttMs", "jitterMs", "lossPercent", "encodingMs", "decodingMs",
    "bitrateMbps", "streamFps", "encodedFps", "framePacingMs",
    "presentationGapMs", "bufferMs", "dropped", "freezes", "freezeMs",
)


def timestamp(sample):
    value = datetime.fromisoformat(sample["at"])
    if value.utcoffset() is None:
        raise ValueError("sample timestamps must include a timezone")
    return value.timestamp()


def summarize(path, expected_transport, buffer_target=None):
    payload = json.loads(path.read_text())
    if payload.get("version") != 1:
        raise ValueError(f"{path}: unsupported export version")
    rows = payload["samples"]
    if len(rows) < 2:
        raise ValueError(f"{path}: missing samples")
    times = list(map(timestamp, rows))
    gaps = [after - before for before, after in zip(times, times[1:])]
    if any(gap <= 0 or gap > 5 for gap in gaps):
        raise ValueError(f"{path}: samples are out of order or contain a gap exceeding 5 seconds")
    if times[-1] - times[0] < 600:
        raise ValueError(f"{path}: record at least 600 continuous seconds")
    if any(row.get("transport") != expected_transport for row in rows):
        raise ValueError(f"{path}: expected {expected_transport} throughout the sample window")

    if expected_transport == "Direct · UDP":
        if any("bufferTargetMs" not in row or row["bufferTargetMs"] != buffer_target for row in rows):
            raise ValueError(f"{path}: unexpected receiver buffer target for this phase")

    for field in ("gpu", "resolution", "codec"):
        values = {row.get(field) for row in rows if row.get(field)}
        if len(values) > 1:
            raise ValueError(f"{path}: {field} changed during the run")

    result = {"seconds": round(times[-1] - times[0], 2), "samples": len(rows)}
    result.update({field: next((row[field] for row in rows if row.get(field)), None)
                   for field in ("gpu", "resolution", "codec")})
    for metric in METRICS:
        values = sorted(value for row in rows
                        if (value := row.get(metric)) is not None
                        and type(value) in (int, float) and math.isfinite(value) and value >= 0)
        result[metric] = {"available": len(values)}
        if values:
            result[metric].update({f"P{p}": round(values[math.ceil(len(values) * p / 100) - 1], 3)
                                   for p in (50, 95, 99)})
            if metric in ("dropped", "freezes", "freezeMs"):
                result[metric]["total"] = round(sum(values), 3)
    for key in ("presentationGapsMs", "decodeSamplesMs", "receiveToSubmitSamplesMs", "submitToDisplaySamplesMs"):
        values = sorted(number for row in rows for number in row.get(key, [])
                        if type(number) in (int, float) and math.isfinite(number) and number >= 0)
        result[key] = {"available": len(values)}
        if values:
            result[key].update({f"P{p}": round(values[math.ceil(len(values) * p / 100) - 1], 3)
                                for p in (50, 95, 99)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for phase in ("relay", "direct", "low"):
        parser.add_argument(phase, type=Path)
    parser.add_argument("--buffer-target", type=int, choices=(10, 17, 20, 30, 50), default=17)
    args = parser.parse_args()
    try:
        results = {
            phase: summarize(getattr(args, phase), transport, target)
            for phase, transport, target in (
                ("relay", "Relay · WebSocket", None), ("direct", "Direct · UDP", None), ("low", "Direct · UDP", args.buffer_target),
            )
        }
        for field in ("gpu", "resolution", "codec"):
            values = {result[field].lower().removeprefix("video/").split(" / ")[0].replace("×", "x")
                      for result in results.values() if result[field]}
            if len(values) > 1:
                raise ValueError(f"{field} differs across runs")
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
