"""Evaluate complete GTA QA receipts against the protected LAN reference."""
import argparse
from hashlib import sha256
from collections import defaultdict
import json
from pathlib import Path


def rates(path):
    stages = defaultdict(list)
    for line in path.read_text().splitlines():
        fields = line.split(maxsplit=3)
        if len(fields) == 4 and fields[0] == "PILOT_FRAME":
            stages[fields[2]].append(float(fields[1]))
    result = {}
    for stage in ("trace_selected", "trace_encode_in", "trace_encode_out", "trace_pacer_out"):
        stamps = stages[stage]
        elapsed = (max(stamps) - min(stamps)) / 1000 if stamps else 0
        if elapsed < 30:
            raise ValueError(f"Missing 30-second sender trace for {stage}")
        result[stage] = (len(stamps) - 1) / elapsed
    return result


def stability(series):
    if len(series) < 121:
        raise ValueError("Expected at least 120 gameplay windows")
    for a, b in zip(series, series[1:]):
        if not 0 < b["atMs"] - a["atMs"] <= 8000:
            raise ValueError("Invalid or interrupted browser sampling")
        if b["decoded"] <= a["decoded"] or b["presented"] <= a["presented"] or b["freezes"] < a["freezes"]:
            raise ValueError("Stalled or reset browser counters")
    first, last = series[0], series[-1]
    duration = (last["atMs"] - first["atMs"]) / 1000
    if duration < 600:
        raise ValueError("Expected at least 600 seconds in verified gameplay")
    return {
        "seconds": duration,
        "decoded_fps": (last["decoded"] - first["decoded"]) / duration,
        "estimated_presented_fps": (last["presented"] - first["presented"]) / duration,
        "freezes": last["freezes"] - first["freezes"],
    }


def latency_summary(analysis):
    correlation = analysis["reaction_correlation"]
    latency = analysis["first_presented_reaction_latency"]
    if (correlation["matched_local_frames"] < 20 or correlation["matched_presentations"] < 12
            or latency["samples"] < 20):
        raise ValueError("Insufficient camera-to-presentation matches")
    return {"matches": latency["samples"], "exact_matches": correlation["matched_presentations"],
            "p50_ms": latency["p50_ms"], "p95_ms": latency["p95_ms"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt_dir", type=Path)
    args = parser.parse_args()
    root = args.receipt_dir

    def read(name):
        return json.loads((root / name).read_text())

    swapchains = read("native.json")["swapchains"]
    if len(swapchains) != 1:
        raise ValueError("Expected a single GTA swapchain in the native reference scene")
    native = swapchains[0]["fps"]
    capture = read("capture.json")["results"][0]
    if capture["api"] != "dxgi-local-nvenc" or capture["camera_events"] < 100:
        raise ValueError("Capture receipt is missing the local NVENC gameplay comparison")
    receipt = read("input.json")
    timing = rates(root / "pipeline.log")
    playback = stability(read("stability.json"))
    latency = latency_summary(read("latency.json"))
    reference_path = Path(__file__).resolve().parents[1] / "docs/WINDOWS_GOLDEN_LAN_LATENCY.json"
    reference_bytes = reference_path.read_bytes()
    if sha256(reference_bytes).hexdigest() != "cfe9ba970ef95396a65b9915ec5ade6ff48b3345c913f1ad41e911b19c0588b3":
        raise ValueError("The Golden latency reference was modified")
    reference_report = json.loads(reference_bytes)
    if reference_report["commit"] != "a81138bd2037a95eb93a6af5b526bfb56c2df009":
        raise ValueError("Unexpected Golden latency reference")
    references = [latency_summary(report) for report in (reference_report, *reference_report["repeat_auto"])]
    p50_limit = max(run["p50_ms"] for run in references) + 5
    p95_limit = max(run["p95_ms"] for run in references) + 10
    gates = {
        "native": native >= 140,
        "distinct_capture": capture["distinct_fps"] >= 58,
        "sender_cadence": all(59 <= rate <= 61 for rate in timing.values()),
        "input": receipt["attempted"] >= 1 and receipt["keyPackets"] >= 1
        and receipt["motionPackets"] >= 100 and receipt["accepted"] >= 100
        and receipt["focused"] == receipt["received"],
        "playback": playback["decoded_fps"] >= 59 and playback["estimated_presented_fps"] >= 55
        and playback["freezes"] == 0,
        "comparable_latency": latency["p50_ms"] <= p50_limit and latency["p95_ms"] <= p95_limit,
    }
    print(json.dumps({"gates": gates, "native_fps": native, "distinct_capture_fps": capture["distinct_fps"],
                      "sender_fps": timing, "playback": playback, "latency": latency,
                      "latency_limits_ms": {"p50": p50_limit, "p95": p95_limit}}, indent=2, allow_nan=False))
    return 0 if all(gates.values()) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise SystemExit(f"Invalid or incomplete QA benchmark: {exc}") from exc
