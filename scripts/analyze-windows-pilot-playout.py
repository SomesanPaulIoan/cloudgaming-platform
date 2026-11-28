"""Summarize a continuous Chrome QA receipt using interval WebRTC counters."""
import argparse
from collections import defaultdict
from itertools import groupby
import json
from math import ceil
from pathlib import Path
from statistics import median


def delta(before, after, field):
    if field not in before or field not in after:
        return None
    return after[field] - before[field]


def rate(before, after, numerator, denominator, scale=1000):
    value = delta(before, after, numerator)
    count = delta(before, after, denominator)
    return scale * value / count if value is not None and count and count > 0 and value >= 0 else None


def inbound(rows, kind):
    return next((row for row in rows if row.get("kind") == kind), {})


def interval(before, after):
    old = inbound(before["streams"], "video")
    new = inbound(after["streams"], "video")
    old_audio = inbound(before["streams"], "audio")
    audio = inbound(after["streams"], "audio")
    duration = after["at"] - before["at"]
    if duration <= 0 or not old or old["id"] != new.get("id"):
        return {}
    video_metrics = {
        "actual_ms": "jitterBufferDelay",
        "target_ms": "jitterBufferTargetDelay",
        "minimum_ms": "jitterBufferMinimumDelay",
    }
    metrics = {key: rate(old, new, field, "jitterBufferEmittedCount")
               for key, field in video_metrics.items()}
    if metrics["target_ms"] is not None and metrics["minimum_ms"] is not None:
        metrics["target_above_minimum_ms"] = metrics["target_ms"] - metrics["minimum_ms"]
    for key, field in video_metrics.items():
        if old_audio.get("id") == audio.get("id"):
            metrics["audio_" + key] = rate(old_audio, audio, field, "jitterBufferEmittedCount")
    metrics["decode_ms"] = rate(old, new, "totalDecodeTime", "framesDecoded")
    metrics["processing_ms"] = rate(old, new, "totalProcessingDelay", "framesDecoded")
    metrics["assembly_ms"] = rate(old, new, "totalAssemblyTime", "framesAssembledFromMultiplePackets")
    metrics["rtp_jitter_ms"] = 1000 * new["jitter"] if "jitter" in new else None
    metrics["rtt_ms"] = 1000 * after["pair"]["currentRoundTripTime"] if "currentRoundTripTime" in after["pair"] else None
    metrics["nack_delta"] = delta(old, new, "nackCount")
    metrics["loss_delta"] = delta(old, new, "packetsLost")
    metrics["freeze_delta"] = delta(old, new, "freezeCount")
    metrics["webrtc_dropped_delta"] = delta(old, new, "framesDropped")
    quality_before, quality_after = before.get("quality", {}), after.get("quality", {})
    total = delta(quality_before, quality_after, "totalVideoFrames")
    dropped = delta(quality_before, quality_after, "droppedVideoFrames")
    if total is not None and dropped is not None and 0 <= dropped <= total:
        metrics["element_dropped_delta"] = dropped
        metrics["element_nondropped_fps"] = 1000 * (total - dropped) / duration
    for key, field in (("decoded_fps", "framesDecoded"), ("received_fps", "framesReceived"),
                       ("rendered_fps", "framesRendered"), ("bitrate_kbps", "bytesReceived")):
        count = delta(old, new, field)
        stats_duration = delta(old, new, "timestamp") or duration
        metrics[key] = (count * (8 if key == "bitrate_kbps" else 1000) / stats_duration
                        if count is not None and stats_duration > 0 else None)
    frame, prior = after.get("frame") or {}, before.get("frame") or {}
    if "presentedFrames" in frame and "presentedFrames" in prior:
        display_duration = frame.get("expectedDisplayTime", after["at"]) - prior.get("expectedDisplayTime", before["at"])
        if display_duration > 0:
            metrics["presented_fps"] = 1000 * (frame["presentedFrames"] - prior["presentedFrames"]) / display_duration
    if "receiveTime" in frame and "expectedDisplayTime" in frame:
        metrics["receive_to_present_ms"] = frame["expectedDisplayTime"] - frame["receiveTime"]
    if "captureTime" in frame and "expectedDisplayTime" in frame:
        metrics["capture_to_present_ms"] = frame["expectedDisplayTime"] - frame["captureTime"]
    if "estimatedPlayoutTimestamp" in audio and "estimatedPlayoutTimestamp" in new:
        metrics["reported_playout_timestamp_difference_ms"] = audio["estimatedPlayoutTimestamp"] - new["estimatedPlayoutTimestamp"]
    if "rtpTimestamp" in frame and "rtpTimestamp" in prior and "receiveTime" in frame and "receiveTime" in prior:
        rtp_ms = ((frame["rtpTimestamp"] - prior["rtpTimestamp"]) & 0xffffffff) / 90
        arrival_ms = frame["receiveTime"] - prior["receiveTime"]
        if 0 < rtp_ms < 2 * duration:
            metrics["arrival_minus_rtp_ms"] = arrival_ms - rtp_ms
    return metrics


def summary(windows):
    series = defaultdict(list)
    for row in windows:
        for key, value in row.items():
            if value is not None:
                series[key].append(value)
    output = {}
    for key, samples in series.items():
        samples.sort()
        output[key] = {"n": len(samples), "median": round(median(samples), 2),
                       "p95": round(samples[ceil(len(samples) * .95) - 1], 2),
                       "p99": round(samples[ceil(len(samples) * .99) - 1], 2)}
        if key.endswith("_delta"):
            output[key]["sum"] = sum(samples)
    return output


def analyze(rows):
    origin = rows[0]["at"]
    phases = defaultdict(list)
    minutes = defaultdict(list)
    periods = []
    arrival_error = 0
    arrival_intervals = 0
    for before, after in zip(rows, rows[1:]):
        values = interval(before, after)
        if not values:
            continue
        if before["phase"] == after["phase"]:
            phases[after["phase"]].append(values)
            if not periods or periods[-1]["phase"] != after["phase"]:
                periods.append({"phase": after["phase"], "from_seconds": round((before["at"] - origin) / 1000, 2),
                                "windows": []})
            periods[-1]["windows"].append(values)
            periods[-1]["to_seconds"] = round((after["at"] - origin) / 1000, 2)
        minutes[int(((before["at"] + after["at"]) / 2 - origin) // 60000)].append(values)
        if "arrival_minus_rtp_ms" in values:
            arrival_error += values["arrival_minus_rtp_ms"]
            arrival_intervals += 1
    duration = rows[-1]["at"] - origin
    for period in periods:
        period["summary"] = summary(period.pop("windows"))
    paths = {tuple(sorted((key, stream[key]) for key in ("decoderImplementation", "powerEfficientDecoder")
                          if key in stream)) for row in rows if (stream := inbound(row["streams"], "video"))}
    return {"duration_seconds": round(duration / 1000, 2), "samples": len(rows),
            "decoder_paths": [dict(path) for path in sorted(paths) if path],
            "routes": sorted({row["route"] for row in rows if row.get("route")}),
            "rtp_arrival_error_ms": round(arrival_error, 2) if arrival_intervals else None,
            "rtp_arrival_intervals": arrival_intervals,
            "periods": periods,
            "minutes": {minute: summary(values) for minute, values in minutes.items()},
            "phases": {phase: summary(values) for phase, values in phases.items()}}


def synchronization(rows):
    reports = []
    clocks = {}
    for row in rows:
        by_kind = {report["kind"]: report for report in row["reports"] if "remoteTimestamp" in report}
        if "audio" in by_kind and "video" in by_kind:
            reports.append(by_kind["audio"]["remoteTimestamp"] - by_kind["video"]["remoteTimestamp"])
    for kind, khz in (("audio", 48), ("video", 90)):
        points = [(row["at"], item["source"][0]) for row in rows for item in row["sources"]
                  if item["kind"] == kind and len(item["source"]) == 1]
        media_elapsed = browser_elapsed = 0
        for (before_at, before), (after_at, after) in zip(points, points[1:]):
            duration = after_at - before_at
            rtp = ((after["rtpTimestamp"] - before["rtpTimestamp"]) & 0xffffffff) / khz
            if before["source"] == after["source"] and 0 < rtp < 2 * duration:
                media_elapsed += rtp
                browser_elapsed += duration
        if browser_elapsed:
            clocks[kind] = {"sampled_seconds": round(browser_elapsed / 1000, 2),
                            "rtp_minus_browser_elapsed_ms": round(media_elapsed - browser_elapsed, 2),
                            "apparent_drift_ppm": round((media_elapsed / browser_elapsed - 1) * 1e6, 2)}
    return {"rtcp_audio_minus_video_sender_report_ms": summary(
                [{"difference_ms": value} for value in reports]).get("difference_ms"),
            "rtp_clock_estimates": clocks}


def presentation_pacing(rows, earliest):
    frames = [frame for row in rows for frame in row.get("pacing", [])
              if frame.get("display", 0) >= earliest]
    if len(frames) < 2:
        return None
    gaps = [after["display"] - before["display"] for before, after in zip(frames, frames[1:])
            if after["display"] > before["display"]]
    elapsed = frames[-1]["display"] - frames[0]["display"]
    if elapsed <= 0 or not gaps:
        return None
    return {
        "callbacks": len(frames),
        "span_seconds": round(elapsed / 1000, 3),
        "callback_fps": round((len(frames) - 1) * 1000 / elapsed, 2),
        "presented_fps": round((frames[-1]["frames"] - frames[0]["frames"]) * 1000 / elapsed, 2),
        "callback_gap_ms": summary([{"duration": value} for value in gaps])["duration"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", type=Path)
    parser.add_argument("--sync", type=Path, help="Paired RTCP sender reports and RTP source snapshots")
    parser.add_argument("--from-at", type=float, default=0, help="First verified gameplay time, on the browser clock")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.series.read_text().splitlines()]
    def connected(row):
        return "streams" in row and row.get("state", "connected") == "connected"

    runs = [list(group) for active, group in groupby(rows, key=connected) if active]
    if not runs or max(map(len, runs)) < 2:
        parser.error("at least two WebRTC samples are required")
    samples = max(runs, key=lambda run: run[-1]["at"] - run[0]["at"])
    result = analyze(samples)
    if pacing := presentation_pacing(samples, args.from_at):
        result["presentation_pacing"] = pacing
    if args.from_at:
        in_game = [sample for sample in samples if sample["at"] >= args.from_at]
        if len(in_game) >= 2:
            result["gameplay"] = analyze(in_game)
    result["failures"] = [row["failure"] for row in rows if "failure" in row]
    if args.sync:
        result["synchronization"] = synchronization([json.loads(line) for line in args.sync.read_text().splitlines()])
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
