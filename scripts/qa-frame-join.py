"""Join private QA frame events without subtracting unrelated host clocks."""
import argparse
from bisect import bisect_left, bisect_right
import gzip
from collections import defaultdict
import json
from pathlib import Path
from statistics import quantiles


def records(path):
    with path.open() as source:
        return [json.loads(line) for line in source]


def sender_trace(path):
    frames = defaultdict(dict)
    loop_events = []
    gc_events = []
    callbacks = []
    with gzip.open(path, "rt") as source:
        for line in source:
            if not line.endswith("\n"):
                continue
            stage, captured, at, *fields = line.split()
            captured, at = int(captured), int(at)
            if stage == "loop_callback":
                wall, cpu, name = fields
                callbacks.append((captured, int(wall), int(cpu), name))
                continue
            values = list(map(int, fields))
            if stage in ("loop", "gc"):
                (loop_events if stage == "loop" else gc_events).append((captured, values[0]))
                continue
            frame = frames[captured]
            frame[stage] = at
            if stage == "bridge":
                frame["encode_input"], frame["encode_output"] = values
            elif stage == "callback":
                frame["post"] = values[0]
                if len(values) > 1:
                    frame["native_id"] = values[1]
                if len(values) > 2:
                    frame["python_entry"] = values[2]
            elif stage == "enqueue":
                frame["rtp_id"] = values[0]
    for capture, frame in frames.items():
        frame["capture"] = capture
    candidates = {frame["rtp_id"]: frame for frame in frames.values() if "rtp_id" in frame}
    return candidates, frames, loop_events, gc_events, callbacks


def marker_pair(egress, ingress):
    incoming = {(r["rtpId"], r["sequence"]): r["at"] for r in reversed(ingress)}
    paired = {}
    for row in egress:
        key = row["rtpId"], row["sequence"]
        if key in incoming:
            paired.setdefault(row["rtpId"], (row["at"], incoming[key]))
    return paired


def interval(before, after, key):
    if key not in before or key not in after:
        return None
    return round((after[key] - before[key]) / 1e6, 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--label", default="50ms-15")
    args = parser.parse_args()
    base = args.directory / args.label
    packet_logs = [records(base.with_name(base.name + suffix)) for suffix in
                   ("-rtp-edge.jsonl", "-rtp-browser.jsonl")]
    markers = marker_pair(*packet_logs)
    sender, frame_records, loop, gc, callbacks = sender_trace(base.with_name(base.name + "-sender.tsv.gz"))
    all_frames = sorted(frame_records)
    encoder_spans = [(frame["encode_output"] - frame["encode_input"]) / 1e6
                     for frame in frame_records.values() if "encode_input" in frame]
    encoder_percentiles = {}
    if len(encoder_spans) >= 2:
        cuts = quantiles(encoder_spans, n=1000, method="inclusive")
        encoder_percentiles = {f"p{percent:g}": round(cuts[round(percent * 10) - 1], 3)
                               for percent in (50, 95, 99, 99.9)}
        encoder_percentiles["max"] = round(max(encoder_spans), 3)
    browser = json.loads(base.with_suffix(".json").read_text())
    rows = [row for sample in browser["samples"] for row in sample.get("rtpFrameTimeline", [])
            if row[0] in sender and row[0] in markers and row[4] is not None]
    events = []
    for before, after in zip(rows, rows[1:]):
        presentation = after[4] - before[4]
        if presentation < 75:
            continue
        left, right = sender[before[0]], sender[after[0]]
        if left["capture"] >= right["capture"]:
            continue
        tx1, rx1 = markers[before[0]]
        tx2, rx2 = markers[after[0]]
        stages = ("capture", "encode_input", "encode_output", "python_entry", "post", "callback", "bridge_done",
                  "dequeue", "ready", "enqueue", "send_call", "send_return", "sent")
        intervals = {key: interval(left, right, key) for key in stages}
        intervals.update(rigEgress=round((tx2-tx1)*1000, 3), clientIngress=round((rx2-rx1)*1000, 3),
                         presentation=round(presentation, 3))
        if before[1] is not None and after[1] is not None:
            intervals["browserReceive"] = round(after[1]-before[1], 3)
        active_start = left["capture"]
        active_end = right.get("sent", right["capture"])
        # Both probes emit at the end of the stall. A resumed sender can
        # finish before the watchdog runs, so compare the full intervals.
        loop_peak = max((duration for at, duration in loop
                         if at >= active_start and at-duration <= active_end), default=None)
        gc_peak = max((duration for at, duration in gc
                       if at >= active_start and at-duration <= active_end), default=None)
        callback = max((row for row in callbacks if row[0] <= active_end and row[0]+row[1] >= active_start),
                       key=lambda row: row[1], default=None)
        events.append({"rtpIds": [before[0], after[0]],
                       "nativeFrameIds": [left.get("native_id"), right.get("native_id")],
                       "intervalsMs": intervals,
                       "tracedFramesBetween": (bisect_left(all_frames, right["capture"])
                                               - bisect_right(all_frames, left["capture"])),
                       "loopLagAbove5Ms": round(loop_peak/1e6, 3) if loop_peak else None,
                       "gcPauseAbove1Ms": round(gc_peak/1e6, 3) if gc_peak else None,
                       "slowCallback": {"name": callback[3], "wallMs": round(callback[1]/1e6, 3),
                                        "cpuMs": round(callback[2]/1e6, 3)} if callback else None})
    sender_stalls = [(frame["enqueue"], frame["sent"]) for rtp_id, frame in sender.items()
                     if rtp_id in markers and "sent" in frame
                     and frame["sent"] - frame["enqueue"] >= 80_000_000]
    queue_overlap = {
        "atLeast80Ms": len(sender_stalls),
        "withEventLoopLagAtLeast40Ms": sum(
            any(at >= left and at-duration <= right and duration >= 40_000_000
                for at, duration in loop) for left, right in sender_stalls),
        "withGcPauseAtLeast1Ms": sum(
            any(at >= left and at-duration <= right for at, duration in gc)
            for left, right in sender_stalls),
    }
    print(json.dumps({"joinedPresentationCallbacks": len(rows), "gapsAbove75Ms": len(events),
                      "allCapturedEncoderSamples": len(encoder_spans),
                      "allCapturedEncoderSpanMs": encoder_percentiles,
                      "rtpQueueStalls": queue_overlap,
                      "largest": sorted(events, key=lambda x: x["intervalsMs"]["presentation"],
                                        reverse=True)[:12]}, indent=2))


if __name__ == "__main__":
    main()
