"""Summarize screen reactions and independent WebRTC audiovisual counters."""
import argparse
import json
from math import ceil
from pathlib import Path
from runpy import run_path
from statistics import median


def distribution(values):
    ordered = sorted(values)
    if not ordered:
        return {"samples": 0}
    return {"samples": len(ordered), "median": round(median(ordered), 2),
            "p95": round(ordered[ceil(0.95 * len(ordered)) - 1], 2)}


SENDER_BOUNDARIES = {
    "capture_to_nvenc": ("capture_us", "nvenc_begin_us"),
    "nvenc": ("nvenc_begin_us", "nvenc_end_us"),
    "encoded_queue": ("enqueue_us", "dequeue_us"),
    "packetize": ("packetize_begin_us", "packetize_end_us"),
    "paced_transport_handoff": ("packetize_end_us", "handoff_return_us"),
}


def sender_frames(lines):
    for line in lines:
        _, marker, columns = line.partition("PCG_QA_WEBRTC_FRAME ")
        if marker:
            columns = dict(column.split("=", 1) for column in columns.split())
            columns["idr"] = {"true": "1", "false": "0"}.get(columns["idr"], columns["idr"])
            yield {key: int(value) for key, value in columns.items()}


def sender_frame_phases(row):
    return {name: (row[end] - row[start]) / 1000 for name, (start, end) in SENDER_BOUNDARIES.items()
            if 0 < row[start] <= row[end]}


def sender_phases(frames):
    groups = {}
    for frame in frames:
        group = groups.setdefault(frame["session"], {"idr": [], "inter": []})
        group["idr" if frame["idr"] else "inter"].append(sender_frame_phases(frame))

    return {session: {frame_type: {name: distribution(row[name] for row in rows if name in row)
                                   for name in SENDER_BOUNDARIES}
                      for frame_type, rows in group.items()}
            for session, group in groups.items()}


def sunshine_wire_timings(tx_path, rx_path, sender):
    matcher = run_path(str(Path(__file__).with_name("qa-rtp-cadence-join.py")))
    tx, _ = matcher["frame_packets"](tx_path, 42, 96)
    rx, _ = matcher["frame_packets"](rx_path, 42, 96)
    packet_counts = {frame["rtp"]: frame["packets"] for frame in sender}
    complete = {rtp: row for rtp, row in matcher["match_frames"](tx, rx).items()
                if len(tx[rtp]) == packet_counts.get(rtp)}
    return {
        "complete_frames": len(complete),
        "sender_wire_span_ms": distribution((r["tx_last"] - r["tx_first"]) * 1000
                                            for r in complete.values()),
        "receiver_assembly_span_ms": distribution((r["rx_last"] - r["rx_first"]) * 1000
                                                 for r in complete.values()),
    }


def audiovisual(rows):
    if len(rows) < 2:
        raise ValueError("Expected at least two audiovisual counters")
    first, last = rows[0], rows[-1]
    seconds = (last["atMs"] - first["atMs"]) / 1000
    if seconds <= 0:
        raise ValueError("Audiovisual timestamps are not increasing")

    def delta(key):
        return last[key] - first[key]

    def windows(delay, emitted):
        samples = []
        for a, b in zip(rows, rows[1:]):
            count = b[emitted] - a[emitted]
            if count > 0 and b[delay] >= a[delay]:
                samples.append(1000 * (b[delay] - a[delay]) / count)
        return distribution(samples)

    return {
        "seconds": round(seconds, 2),
        "complete_15_minutes": seconds >= 900,
        "canvas_submissions_per_second": round(delta("draws") / seconds, 2),
        "decoded_frames_per_second": round(delta("decoded") / seconds, 2),
        "freeze_count_delta": delta("freezes"),
        "audio_playback_seconds": round(delta("audioTime"), 2),
        "audio_paused_windows": sum(bool(row["audioPaused"]) for row in rows),
        "audio_concealed_samples": delta("concealed"),
        "decoded_audio_energy": delta("energy"),
        "video_jitter_ms_per_frame_by_window": windows("videoDelay", "videoEmitted"),
        "audio_jitter_ms_per_sample_by_window": windows("audioDelay", "audioEmitted"),
        "rtcp_audio_minus_video_ms": distribution(
            row["audioPlayout"] - row["videoPlayout"] for row in rows
            if all(isinstance(row.get(key), (float, int)) for key in ("audioPlayout", "videoPlayout"))
        ),
    }


def moonlight_media(first, last):
    seconds = (last["atMs"] - first["atMs"]) / 1000
    video_start, video_end = first["media"]["video"], last["media"]["video"]
    result = {"seconds": round(seconds, 2), "video_codec": video_end["codec"],
              "video_decoder": video_end.get("decoder"),
              "decoded_fps": round((video_end["decoded"] - video_start["decoded"]) / seconds, 2),
              "freeze_count_delta": video_end["freezeCount"] - video_start["freezeCount"],
              "presentation_estimate_fps": round(
                  (last["presentedEstimate"] - first["presentedEstimate"]) / seconds, 2)}
    for field in ("lost", "dropped"):
        if field in video_start and field in video_end:
            result[f"video_{field}_delta"] = video_end[field] - video_start[field]
    if last.get("distinctRtpFrames", 0):
        result["distinct_compositor_callback_fps"] = round(
            (last["distinctRtpFrames"] - first["distinctRtpFrames"]) / seconds, 2)
    for kind in ("video", "audio"):
        start, end = first["media"][kind], last["media"][kind]
        if start and end and end["emitted"] > start["emitted"]:
            result[f"{kind}_jitter_ms"] = round(
                1000 * (end["delay"] - start["delay"]) / (end["emitted"] - start["emitted"]), 2)
            if kind == "audio" and "audioEnergy" in end:
                result["audio_codec"] = end["codec"]
                result["decoded_audio_energy"] = end["audioEnergy"] - start["audioEnergy"]
        if kind == "audio" and start and end and "concealed" in start and "concealed" in end:
            result["audio_concealed_samples_delta"] = end["concealed"] - start["concealed"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    def read(name):
        return json.loads((args.receipt / name).read_text())

    def reactions(rows):
        commands = [row for row in rows if row.get("command", True)]
        controls = [row for row in rows if not row.get("command", True)]
        result = {"commands": len(commands),
                  **distribution(row["onsetMs"] for row in commands if row["onsetMs"] is not None)}
        if any("command" in row for row in rows) and controls:
            result.update(sham_intervals=len(controls),
                          sham_matches=sum(row["onsetMs"] is not None for row in controls),
                          qualified=result["samples"] >= 30 and len(controls) == 8 and
                          all(row["onsetMs"] is None for row in controls))
            if not result["qualified"]:
                result.pop("median", None)
                result.pop("p95", None)
        return result

    output = {}
    if (args.receipt / "visible.json").exists():
        trials = []
        for phase in read("visible.json"):
            trial = {"renderer": phase["renderer"], **reactions(phase["reactions"])}
            if "before" in phase:
                first, last = phase["before"], phase["after"]
                seconds = (last["atMs"] - first["atMs"]) / 1000
                trial.update(seconds=round(seconds, 2),
                             decoded_fps=round((last["decoded"] - first["decoded"]) / seconds, 2),
                             freeze_count_delta=last["freezes"] - first["freezes"])
                if phase["renderer"] == "video":
                    trial["presentation_estimate_fps"] = round(
                        (last["presentedEstimate"] - first["presentedEstimate"]) / seconds, 2)
            trials.append(trial)
        output["x11_reaction_ms"] = trials
    if (args.receipt / "av-stability.json").exists():
        output["audiovisual"] = audiovisual(read("av-stability.json"))
    if (args.receipt / "native-motion.jsonl").exists():
        lines = (args.receipt / "native-motion.jsonl").read_text().splitlines()
        output["native_reaction_ms"] = reactions([json.loads(line) for line in lines])
    trace_frames = []
    if (args.receipt / "sunshine-frame-trace.log").exists():
        with (args.receipt / "sunshine-frame-trace.log").open() as trace:
            trace_frames = list(sender_frames(trace))
        output["sunshine_sender_phases_ms"] = sender_phases(trace_frames)
        tx_path = args.receipt / "sunshine-rtp-tx.jsonl"
        rx_path = args.receipt / "sunshine-rtp-rx.jsonl"
        if tx_path.exists() and rx_path.exists() and len({frame["session"] for frame in trace_frames}) == 1:
            output["sunshine_wire"] = sunshine_wire_timings(tx_path, rx_path, trace_frames)
    if (args.receipt / "startup.json").exists():
        output["direct_startup"] = read("startup.json")
    if (args.receipt / "revocation.json").exists():
        output["direct_revocation"] = read("revocation.json")
    for filename, key in (("moonlight-web.json", "moonlight_web"),
                          ("sunshine-direct.json", "sunshine_direct")):
        if (args.receipt / filename).exists():
            trial = read(filename)
            if key == "sunshine_direct" and trace_frames and "observedRtpTimestamps" in trial:
                observed = set(trial["observedRtpTimestamps"])
                matched = [frame for frame in trace_frames if frame["rtp"] in observed]
                output["sunshine_sender_gameplay_phases_ms"] = sender_phases(matched)
                if len(matched) >= 2 and len({row["session"] for row in trace_frames}) == 1:
                    begin = min(row["enqueue_us"] for row in matched)
                    end = max(row["enqueue_us"] for row in matched)
                    if end > begin:
                        encoded = [row for row in trace_frames if begin <= row["enqueue_us"] <= end]
                        captures = {row["capture_us"] for row in encoded if row["capture_us"] > 0}
                        output["sunshine_sender_gameplay_cadence"] = {
                            "encoded_fps": round((len(encoded) - 1) * 1e6 / (end - begin), 2),
                            "distinct_capture_timestamp_fps": round(max(0, len(captures) - 1) * 1e6 / (end - begin), 2),
                        }
            output[key] = {"reaction_ms": reactions(trial["reactions"]),
                           **moonlight_media(trial["before"], trial["after"])}
            if "route" in trial["after"]:
                output[key]["route"] = trial["after"]["route"]
            if "timing" in trial:
                output[key]["frame_timing_ms"] = {
                    field: distribution(values) for field, values in trial["timing"].items()
                }
            if "browserClockUncertaintyMs" in trial:
                correlated = [row for row in trial["reactions"] if row.get("command") and
                              "browserPointerMs" in row and row["onsetMs"] is not None]
                outliers = sorted(correlated, key=lambda row: row["onsetMs"], reverse=True)[:5]
                output[key]["browser_pointer_correlation"] = {
                    "clock_uncertainty_ms": round(trial["browserClockUncertaintyMs"], 3),
                    "input_to_browser_ms": distribution(row["browserPointerMs"] for row in correlated),
                    "slowest_reactions": [{"trial": row["trial"], "input_to_browser_ms": round(row["browserPointerMs"], 2),
                                           "input_to_x11_ms": round(row["onsetMs"], 2)}
                                          for row in outliers],
                }
                if trace_frames and len({row["session"] for row in trace_frames}) == 1:
                    by_timestamp = {frame["rtp"]: frame for frame in trace_frames}
                    output[key]["slow_reaction_frame_candidates"] = [
                        {"trial": row["trial"], "x11_reaction_ms": row["onsetMs"], "frames": [
                            {**candidate, "sender_ms": {
                                stage: round(ms, 2)
                                for stage, ms in sender_frame_phases(by_timestamp[candidate["rtp"]]).items()
                            }} for candidate in row.get("presentationCandidates", ())
                            if candidate["rtp"] in by_timestamp
                        ]} for row in outliers
                    ]
    for filename, key in (("moonlight-web-stability.json", "moonlight_web_stability"),
                          ("sunshine-direct-stability.json", "sunshine_direct_stability")):
        if not (args.receipt / filename).exists():
            continue
        rows = read(filename)
        result = moonlight_media(rows[0], rows[-1])
        result["complete_15_minutes"] = rows[-1]["atMs"] - rows[0]["atMs"] >= 900_000
        if "route" in rows[-1]:
            result["route"] = rows[-1]["route"]
        windows = [moonlight_media(a, b) for a, b in zip(rows, rows[1:])]
        result["minimum_window_presentation_estimate_fps"] = min(
            window["presentation_estimate_fps"] for window in windows)
        result["non_fullscreen_or_unlocked_windows"] = sum(
            not row["fullscreen"] or not row["locked"] for row in rows)
        result["audio_windows_without_sample_progress"] = sum(
            "audio_jitter_ms" not in window for window in windows)
        audio_rows = [row for row in rows if row["media"]["audio"]]
        if len(audio_rows) > 1:
            audio = moonlight_media(audio_rows[0], audio_rows[-1])
            result["observed_audio_seconds"] = audio["seconds"]
            result["first_audio_observation_seconds"] = round(
                (audio_rows[0]["atMs"] - rows[0]["atMs"]) / 1000, 2)
            for field in ("audio_codec", "decoded_audio_energy", "audio_jitter_ms"):
                if field in audio:
                    result[field] = audio[field]
        for kind in ("video", "audio"):
            jitter = f"{kind}_jitter_ms"
            result[f"{kind}_jitter_windows_ms"] = distribution(
                window[jitter] for window in windows if jitter in window)
        result["rtcp_audio_minus_video_ms"] = distribution(
            row["media"]["audio"]["estimatedPlayout"] - row["media"]["video"]["estimatedPlayout"]
            for row in rows
            if all(isinstance((row["media"][kind] or {}).get("estimatedPlayout"), (float, int))
                   for kind in ("video", "audio"))
        )
        output[key] = result
    if (args.receipt / "av-sync.json").exists():
        trial = read("av-sync.json")
        output["av_sync"] = {
            "audio_events": len(trial["audio"]),
            "visual_events": len(trial["visual"]),
            "audio_minus_video_ms": distribution(trial["offsetsMs"]),
            "absolute_offset_ms": distribution([abs(value) for value in trial["offsetsMs"]]),
        }
        if (args.receipt / "av-source.json").exists():
            source = read("av-source.json")
            if "error" in source:
                output["av_sync"]["source_error"] = source["error"]
            else:
                pending = list(source["audio"])
                offsets = []
                for flash in source["visual"]:
                    for index, tone in enumerate(pending):
                        if abs(tone - flash) <= 350:
                            offsets.append(pending.pop(index) - flash)
                            break
                output["av_sync"]["source_audio_minus_video_ms"] = distribution(offsets)
                if offsets and trial["offsetsMs"]:
                    output["av_sync"]["difference_of_medians_ms"] = round(
                        median(trial["offsetsMs"]) - median(offsets), 2)
    if not output:
        parser.error("No browser QA receipts were found")
    print(json.dumps(output, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
