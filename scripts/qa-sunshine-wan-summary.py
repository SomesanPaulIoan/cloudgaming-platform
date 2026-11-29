"""Summarize a qualified Sunshine WAN browser benchmark using counter deltas."""
import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median


def percentiles(samples):
    ordered = sorted(samples)
    return {
        "p50": round(median(ordered), 2),
        "p95": round(ordered[ceil(len(ordered) * .95) - 1], 2),
        "p99": round(ordered[ceil(len(ordered) * .99) - 1], 2),
    }


def summarize(records):
    data = next((row for row in reversed(records) if "checkpoints" in row), None)
    if not data or not data["checkpoints"]:
        raise ValueError("Missing completed browser benchmark")
    if not any(row.get("qualified") is True for row in records):
        raise ValueError("Gameplay preflight did not pass")

    commands, sham = [], []
    for trial in data["correlation"]:
        if trial["control"]:
            sham.append(trial)
        elif trial["dispatched"]:
            commands.append(trial)
    matches = [row for row in commands if row.get("reaction") is not None]
    if len(matches) < 30 or len(sham) < 8 or any(row.get("reaction") is not None for row in sham):
        raise ValueError("Insufficient clean, correlated gameplay reactions")

    initial = data["first"]
    checkpoints = data["checkpoints"]
    end = checkpoints[-1]
    duration = (end["ms"] - initial["ms"]) / 1000
    if duration <= 0:
        raise ValueError("Invalid sampling interval")
    route = (end["local"], end["remote"], end["protocol"])
    if any((row.get("local"), row.get("remote"), row.get("protocol")) != route
           for row in [initial, *checkpoints]):
        raise ValueError("The ICE route type changed during the trial")

    def video(sample):
        return next(row for row in sample["inbound"] if row["kind"] == "video")

    def rate(before, after):
        return round((after - before) / duration, 2)

    report = {
        "seconds": round(duration, 2),
        "route": route,
        "matched_commands": len(matches),
        "dispatched_commands": len(commands),
        "sham_trials": len(sham),
        "input_to_estimated_display_ms": percentiles(row["reaction"] for row in matches),
        "fps_decoded": rate(video(initial)["frames"], video(end)["frames"]),
        "rtp_callback_rate": rate(initial["distinct"], end["distinct"]),
        "freeze_count": video(end)["freeze"] - video(initial)["freeze"],
    }
    if "submitted" in initial and "submitted" in end:
        report["frames_submitted_per_second"] = rate(initial["submitted"], end["submitted"])
    if "bytes" in initial and "bytes" in end:
        report["ice_received_mbps"] = round((end["bytes"] - initial["bytes"]) * 8 / duration / 1e6, 2)
    frame_matches = [row["frame"] for row in matches
                     if row.get("frame", {}).get("submitMs") is not None]
    if frame_matches:
        report["reaction_submit_to_estimated_display_ms"] = percentiles(
            row["estimatedMs"] - row["submitMs"] for row in frame_matches
        )
        report["reaction_frames_with_submit_time"] = len(frame_matches)
        received = [row for row in frame_matches if row.get("arrivedMs") is not None]
        if received:
            report["command_to_reaction_receive_ms"] = percentiles(row["arrivedMs"] for row in received)
            report["reaction_receive_to_submit_ms"] = percentiles(
                row["submitMs"] - row["arrivedMs"] for row in received
            )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", nargs="+", type=Path)
    args = parser.parse_args()
    for path in args.receipts:
        try:
            records = [json.loads(line.removeprefix("RESULT "))
                       for line in path.read_text().splitlines() if line.startswith("RESULT ")]
            result = summarize(records)
        except ValueError as error:
            parser.error(f"{path}: {error}")
        print(json.dumps({"receipt": path.name, **result}))


if __name__ == "__main__":
    main()
