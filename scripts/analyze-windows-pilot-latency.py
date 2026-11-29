"""Correlate the private pilot's monotonic browser, Windows and RTP receipts."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
import json
from pathlib import Path
import re

PTS = re.compile(r"pts: (\d+):(\d+):(\d+)\.(\d+)")
BUFFER_BYTES = re.compile(r"\((\d+) bytes,")
ENCODER_ORIGIN_NS = 1000 * 3600 * 10**9


def distribution(values, unit="ms"):
    values = sorted(values)
    if not values:
        return {"samples": 0}
    return {"samples": len(values), **{
        f"p{p}_{unit}": round(values[(len(values) - 1) * p // 100], 2)
        for p in (50, 95, 99, 100)
    }}


def browser_playout(receipt):
    before, after = receipt["playout"]["before"], receipt["playout"]["after"]
    elapsed = (after["atMs"] - before["atMs"]) / 1000
    delta = {field: after["rtc"][field] - value for field, value in before["rtc"].items()
             if field in after["rtc"]}
    emitted = delta.get("jitterBufferEmittedCount", 0)
    result = {
        "offer": after["offer"],
        "answer": after["answer"],
        "elapsed_seconds": round(elapsed, 3),
        "decoded_fps": round(delta["framesDecoded"] / elapsed, 2) if elapsed > 0 and "framesDecoded" in delta else None,
        "freezes": delta.get("freezeCount"),
        "frames_dropped": delta.get("framesDropped"),
        "jitter_buffer_ms_per_frame": {
            field: round(value * 1000 / emitted, 2)
            for field, value in delta.items() if emitted > 0 and field.endswith("Delay")
        },
        "receive_to_expected_display_ms": distribution(
            sample["receiveToDisplayMs"] for sample in receipt["frames"]
            if sample.get("receiveToDisplayMs") is not None
        ),
        "expected_display_gap_ms": distribution(
            sample["displayGapMs"] for sample in receipt["frames"]
            if sample.get("displayGapMs") is not None
        ),
    }
    if "audio" in before and "audio" in after:
        audio = {field: after["audio"][field] - value for field, value in before["audio"].items()
                 if field in after["audio"]}
        samples = audio.get("jitterBufferEmittedCount", 0)
        result["audio"] = {
            "packets": audio.get("packetsReceived"),
            "jitter_buffer_ms_per_sample": (
                round(1000 * audio["jitterBufferDelay"] / samples, 2) if samples > 0 else None
            ),
            "audio_energy": audio.get("totalAudioEnergy"),
            "concealed_samples": audio.get("concealedSamples"),
            "element_seconds": round(after["audioOutput"]["currentTime"] -
                                     before["audioOutput"]["currentTime"], 3),
        }
    return result


def read_trace(path):
    frames = defaultdict(dict)
    pixels = []
    native = defaultdict(list)
    visual_pts = {}
    rtp_by_pts = {}
    for line in path.read_text().splitlines():
        if not line.startswith("PILOT_FRAME "):
            continue
        _, timestamp, stage, value = line.split(" ", 3)
        at = float(timestamp)
        if stage in {"trace_rtp", "trace_visual", "trace_audio_rtp", "trace_pacer_in", "trace_pacer_out"}:
            fields = value.split()
            key = int(fields[0])
            # A later RTX marker can reuse the original video's RTP timestamp.
            frames[stage].setdefault(key, at)
            if stage == "trace_rtp" and len(fields) > 1 and int(fields[1]) >= 0:
                rtp_by_pts[int(fields[1]) % ENCODER_ORIGIN_NS] = key
            if stage == "trace_audio_rtp" and len(fields) > 1 and int(fields[1]) >= 0:
                frames["trace_audio_rtp_pts"][int(fields[1]) % ENCODER_ORIGIN_NS] = at
            if stage == "trace_visual" and len(fields) > 2 and int(fields[2]) >= 0:
                visual_pts[key] = int(fields[2]) % ENCODER_ORIGIN_NS
        elif stage == "trace_pixels":
            pixels.append((at, float(value)))
        elif stage == "trace_visual_followup":
            seq, _, pts = value.split()
            if int(pts) >= 0:
                native[stage].append((int(seq), int(pts) % ENCODER_ORIGIN_NS))
        elif stage in {"trace_encoded_queue_level", "trace_whip_clock_ms"}:
            native[stage].append(float(value))
        elif stage in {"trace_pipeline_latency", "trace_audio_source_latency"}:
            native[stage] = [int(field) for field in value.split()]
        elif stage == "trace_video_pay_in" and int(value) >= 0:
            frames[stage][int(value) % ENCODER_ORIGIN_NS] = at
        elif stage == "trace_appsrc_out":
            pts, level = map(int, value.split())
            if pts >= 0:
                frames[stage][pts % ENCODER_ORIGIN_NS] = at
                native["appsrc_level"].append(level)
        elif stage == "trace_gcc":
            estimate, ceiling, encoder = map(int, value.split())
            native[stage].append((estimate, ceiling, encoder))
        elif stage == "trace_sender_cpu":
            native[stage].append((at, float(value)))
        elif stage == "trace_wire_clock":
            sent, epoch_ns = value.split()
            native[stage].append((at, float(sent), int(epoch_ns)))
        elif stage == "trace_transport_octets":
            native[stage].append((at, *map(int, value.split())))
        elif stage == "trace_ulp_fec":
            native[stage].append((at, *map(int, value.split())))
        elif stage == "trace_pacer_mix":
            padding, *payload_types = value.split()
            native[stage].append((at, int(padding), dict(
                (int(kind), int(size)) for kind, size in (pair.split(":") for pair in payload_types)
            )))
        elif match := PTS.search(value):
            h, m, s = map(int, match.groups()[:3])
            pts = ((h * 60 + m) * 60 + s) * 10**9 + int(match[4].ljust(9, "0"))
            # NVENC shifts the PTS/DTS origin by 1000 hours in this sender.
            frames[stage][pts % ENCODER_ORIGIN_NS] = at
            if stage == "trace_encode_out" and (size := BUFFER_BYTES.search(value)):
                native["encoded_bytes"].append((at, int(size[1])))
            if stage == "trace_wasapi_out" and "clock-running-ns=" in value:
                running_time = int(value.rsplit("clock-running-ns=", 1)[1])
                native["wasapi_pts_age_ms"].append((running_time - pts) / 1e6)
    before = frames["trace_encode_in"]
    after = sorted((at, pts) for pts, at in frames["trace_encode_out"].items())
    offsets = Counter()
    for pts, at in before.items():
        start = bisect_left(after, (at, 0))
        stop = bisect_left(after, (at + 50, 0))
        offsets.update(pts - encoded_pts for _, encoded_pts in after[start:stop])
    ranked = offsets.most_common(2)
    if ranked:
        offset, matches = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0
        if matches >= 30 and matches * 2 > min(len(before), len(after)) and matches > 2 * runner_up:
            native["encoder_pts_alignment"] = {"offset_ns": offset, "matches": matches}
            for stage in ("encode_out", "parse_out", "whip", "video_pay_in", "appsrc_out"):
                name = "trace_" + stage
                frames[name] = {pts + offset: at for pts, at in frames[name].items()}
            rtp_by_pts = {pts + offset: stamp for pts, stamp in rtp_by_pts.items()}
    return frames, pixels, native, visual_pts, rtp_by_pts


def clock_bounds(records, browser_ms):
    nearby = [record for record in records if abs(record["browserSendMs"] - browser_ms) <= 2200]
    if not nearby:
        return None
    lower = max(record["windowsSendMs"] - record["browserReceiveMs"] for record in nearby)
    upper = min(record["windowsReceiveMs"] - record["browserSendMs"] for record in nearby)
    if lower <= upper:
        return lower, upper
    return None


def delay_bounds(duration, bounds):
    lo, hi = (duration + bound for bound in bounds)
    return [round(max(0, lo), 2), round(hi, 2)] if hi >= 0 else None


def relay_delay(path, timestamps):
    directions = {"relay_in": {}, "relay_out": {}}
    for line in path.read_text().splitlines():
        direction, timestamp, rtp, sequence, ssrc, _ = json.loads(line)
        if direction in directions and rtp in timestamps:
            key = rtp, sequence, ssrc
            directions[direction].setdefault(key, timestamp)
    incoming, outgoing = directions.values()
    return distribution((outgoing[key] - incoming[key]) / 10**6
                        for key in incoming.keys() & outgoing.keys() if outgoing[key] >= incoming[key])


def visual_threshold_sensitivity(pixels, reactions, windows):
    samples = sorted(pixels)
    results = {}
    for threshold in (1.0, 2.0, 3.0):
        delays = []
        baseline_crossings = probes = 0
        for reaction in reactions:
            receipt = windows[reaction["seq"]]
            sent = receipt.get("sendInputEndMonoMs") or receipt["injectEndMonoMs"]
            detected = reaction["windows_local_visual_ms"]
            if detected is None or detected < sent:
                continue
            probes += 1
            quiet = samples[bisect_left(samples, (sent - 200,)):bisect_left(samples, (sent - 30,))]
            baseline_crossings += any(change >= threshold for _, change in quiet)
            observed = samples[bisect_left(samples, (sent,)):bisect_left(samples, (detected + 1,))]
            first = next((stamp for stamp, change in observed if change >= threshold), None)
            if first is not None:
                delays.append(first - sent)
        results[str(threshold)] = {
            "probes": probes, "baseline_crossings": baseline_crossings,
            "sendinput_to_consecutive_frame_change": distribution(delays),
        }
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", type=Path, help="A QA browser segment, as JSON or a JSONL file")
    parser.add_argument("windows_input", type=Path)
    parser.add_argument("pipeline", type=Path)
    parser.add_argument("--relay", type=Path, help="Monotonic header observations from the relay host alone")
    parser.add_argument("--wire-markers", type=Path, help="Rig 2 packet marker timestamps from its direct UDP capture")
    args = parser.parse_args()
    try:
        browser = json.loads(args.browser.read_text())
    except json.JSONDecodeError:
        browser = json.loads(args.browser.read_text().splitlines()[-1])
    windows = {row["seq"]: row for row in json.loads(args.windows_input.read_text())}
    stages, pixels, native, visual_pts, rtp_by_pts = read_trace(args.pipeline)

    stage_delays = {}
    for source, destination in (("selected", "encode_in"), ("encode_in", "encode_out"),
                                ("encode_out", "parse_out"), ("parse_out", "whip"),
                                ("encode_out", "whip"), ("encode_in", "whip"),
                                ("selected", "whip"), ("audio_encode_out", "audio_rtp_pts"),
                                ("whip", "video_pay_in"), ("whip", "appsrc_out"),
                                ("appsrc_out", "video_pay_in")):
        before, after = (stages["trace_" + stage] for stage in (source, destination))
        stage_delays[f"{source}_to_{destination}"] = distribution(
            after[pts] - before[pts] for pts in before.keys() & after.keys()
            if after[pts] >= before[pts]
        )

    by_rtp = {frame["rtp"]: frame for frame in browser["frames"] if frame.get("rtp") is not None}
    results = []
    for response in browser.get("responses", []):
        event_at = response["eventAt"]
        event = next((item for item in browser["inputHttp"]
                      if item.get("eventAt") is not None and abs(item["eventAt"] - event_at) < 2), None)
        if not event or event["seq"] not in windows or not response.get("first"):
            continue
        input_receipt = windows[event["seq"]]
        if not input_receipt["accepted"]:
            continue
        shown = response["first"]
        frame = by_rtp.get(shown["rtp"])
        local = stages["trace_visual"].get(event["seq"])
        rtp = stages["trace_rtp"].get(shown["rtp"])
        predates_input = rtp is not None and rtp < input_receipt["injectStartMonoMs"]
        bounds = clock_bounds(browser.get("clocks", []), event_at)
        row = {
            "seq": event["seq"],
            "browser_event_to_send_ms": event["at"] - event_at,
            "windows_receive_to_inject_start_ms": input_receipt["receiveToInjectStartMs"],
            "windows_receive_to_inject_end_ms": input_receipt["receiveToInjectEndMs"],
            "inject_end_to_local_dxgi_sample_ms": local - input_receipt["injectEndMonoMs"] if local else None,
            "local_sample_to_rtp_of_first_visible_browser_frame_ms": rtp - local if local and rtp else None,
            "browser_receive_to_present_ms": frame.get("receiveToDisplayMs") if frame else None,
            "event_to_visible_ms": None if predates_input else shown["at"],
        }
        if predates_input:
            row["rejected_visual_candidate_ms"] = shown["at"]
        if not predates_input and rtp is not None and frame and frame.get("receiveAtMs") is not None:
            row["combined_transport_ms"] = (
                (frame["receiveAtMs"] - event["at"]) - (rtp - input_receipt["receiveMonoMs"])
            )
        if bounds:
            row["browser_to_windows_ms_bounds"] = delay_bounds(
                input_receipt["receiveMonoMs"] - event["at"], (-bounds[1], -bounds[0])
            )
            row["rtp_to_complete_browser_frame_ms_bounds"] = (
                delay_bounds(frame["receiveAtMs"] - rtp, bounds)
                if frame and rtp and frame.get("receiveAtMs") is not None else None
            )
        results.append(row)

    output = {"windows_stage_delays": stage_delays, "camera_gestures": results}
    if "playout" in browser:
        output["browser_playout"] = browser_playout(browser)
    if args.wire_markers:
        wire = json.loads(args.wire_markers.read_text())
        clocks = sorted(native["trace_wire_clock"])
        lows, highs = [], []
        for pts, selected in stages["trace_selected"].items():
            rtp = rtp_by_pts.get(pts)
            if str(rtp) not in wire:
                continue
            start = bisect_left(clocks, (selected - 1000,))
            end = bisect_left(clocks, (selected + 1000,))
            local = clocks[start:end]
            if not local:
                continue
            egress_ms = float(wire[str(rtp)]) * 1000
            # The host timestamp was taken between Windows send and receive.
            low = max(egress_ms - epoch / 1e6 + sent - selected for _, sent, epoch in local)
            high = min(egress_ms - epoch / 1e6 + received - selected for received, _, epoch in local)
            if low <= high and high >= 0:
                lows.append(max(0, low))
                highs.append(high)
        output["selected_frame_to_physical_marker_bounds"] = {
            "lower": distribution(lows), "upper": distribution(highs)
        }
    if alignment := native["encoder_pts_alignment"]:
        output["encoder_pts_alignment"] = alignment
    for metric in ("receiveToDequeueMs", "jsonDecodeMs", "dequeueToInjectStartMs", "receiveToInjectEndMs"):
        if values := [row[metric] for row in windows.values() if row.get(metric) is not None]:
            output.setdefault("windows_input_stages", {})[metric] = distribution(values)
    exact = []
    shown_reactions = []
    decoded_track = {sample["rtp"]: sample["atMs"] for sample in browser.get("trackTap", [])}
    decoded_reactions = []
    followups = defaultdict(list)
    for seq, pts in native["trace_visual_followup"]:
        followups[seq].append(pts)
    reaction_commands = set()
    windows_receipts = set()
    accepted_commands = set()
    for event in browser.get("inputHttp", []):
        sequence = event["seq"]
        receipt, pts = windows.get(sequence), visual_pts.get(sequence)
        if event.get("eventAt") is None:
            continue
        reaction_commands.add(sequence)
        if not receipt:
            continue
        windows_receipts.add(sequence)
        if not receipt["accepted"]:
            continue
        accepted_commands.add(sequence)
        if pts is None:
            continue
        marker = rtp_by_pts.get(pts)
        displayed = by_rtp.get(marker)
        stamps = {stage: stages["trace_" + stage].get(pts)
                  for stage in ("dxgi", "selected", "encode_in", "encode_out", "whip",
                                "appsrc_out", "video_pay_in")}
        rtp_at = stages["trace_rtp"].get(marker)
        pacer_out = stages["trace_pacer_out"].get(marker)
        if any(stamp is not None and stamp < receipt["injectStartMonoMs"]
               for stamp in (stamps["selected"], rtp_at)):
            continue
        presentation = displayed.get("expectedDisplayAtMs") if displayed else None
        decoded_at = decoded_track.get(marker)
        if decoded_at is not None and decoded_at >= event["at"]:
            decoded_reactions.append({
                "seq": sequence,
                "event_to_decoded_track_ms": decoded_at - event["eventAt"],
                "decoded_track_to_expected_display_ms": (
                    presentation - decoded_at if presentation is not None else None
                ),
            })
        candidates = []
        for candidate in (pts, *followups[sequence]):
            selected_at = stages["trace_selected"].get(candidate)
            frame = by_rtp.get(rtp_by_pts.get(candidate), {})
            shown_at = frame.get("expectedDisplayAtMs")
            if (selected_at is not None and selected_at >= receipt["injectStartMonoMs"]
                    and shown_at is not None and shown_at >= event["at"]):
                candidates.append(shown_at)
        if candidates:
            shown_reactions.append(min(candidates) - event["eventAt"])
        matched = {"seq": sequence, "pts_ns": pts, "rtp": marker,
                      "browser_event_ms": event["eventAt"], "browser_send_ms": event["at"],
                      "windows_receive_ms": receipt["receiveMonoMs"],
                      "windows_inject_start_ms": receipt["injectStartMonoMs"],
                      "windows_inject_end_ms": receipt["injectEndMonoMs"],
                      "windows_local_visual_ms": stages["trace_visual"].get(sequence),
                      "windows_stages_ms": stamps, "rtp_windows_ms": rtp_at,
                      "pacer_in_windows_ms": stages["trace_pacer_in"].get(marker),
                      "pacer_out_windows_ms": pacer_out,
                      "chrome_receive_ms": displayed.get("receiveAtMs") if displayed else None,
                      "chrome_present_ms": presentation,
                      "event_to_same_frame_ms": presentation - event["eventAt"] if presentation is not None else None}
        # The DXGI probe times delivery of the matching source buffer. It
        # cannot timestamp the game's first rendered reaction independently.
        injected = receipt["injectEndMonoMs"]
        dxgi, selected = stamps["dxgi"], stamps["selected"]
        windows_budget = {
            "datachannel_receive_to_mailbox": receipt.get("receiveToMailboxMs"),
            "mailbox_to_dequeue": receipt.get("mailboxToDequeueMs"),
            "datachannel_receive_to_dequeue": receipt.get("receiveToDequeueMs"),
            "json_decode": receipt.get("jsonDecodeMs"),
            "dequeue_to_injection_stage": receipt.get("dequeueToInjectStartMs"),
            "visual_watch_setup": receipt.get("visualWatchMs"),
            "pointer_call_including_sendinput": receipt.get("pointerSendMs"),
            "receive_to_injection_stage_end": receipt.get("receiveToInjectEndMs"),
        }
        send_start, send_end = (receipt.get(key) for key in
                                ("sendInputStartMonoMs", "sendInputEndMonoMs"))
        if send_start is not None and send_end is not None and send_start <= send_end:
            windows_budget["sendinput_call"] = send_end - send_start
            windows_budget["datachannel_receive_to_sendinput"] = send_start - receipt["receiveMonoMs"]
            if dxgi is not None and send_end <= dxgi:
                windows_budget["sendinput_return_to_captured_reaction"] = dxgi - send_end
        if dxgi is not None and injected <= dxgi:
            windows_budget["injection_stage_end_to_captured_reaction"] = dxgi - injected
        if dxgi is not None and selected is not None and dxgi <= selected:
            windows_budget["matching_dxgi_delivery_to_selection"] = selected - dxgi
        matched["windows_reaction_stages_ms"] = {
            name: value for name, value in windows_budget.items() if value is not None and value >= 0
        }
        pacer_in = matched["pacer_in_windows_ms"]
        if rtp_at is not None and pacer_in is not None and rtp_at <= pacer_in:
            matched["rtp_marker_to_pacer_input_ms"] = pacer_in - rtp_at
        if pacer_in is not None and pacer_out is not None and pacer_in <= pacer_out:
            matched["pacer_marker_residence_ms"] = pacer_out - pacer_in
        if bounds := clock_bounds(browser.get("clocks", []), event["eventAt"]):
            matched["browser_to_windows_ms_bounds"] = delay_bounds(
                receipt["receiveMonoMs"] - event["at"], (-bounds[1], -bounds[0]))
            if matched["chrome_receive_ms"] is not None and rtp_at is not None:
                matched["rtp_to_complete_browser_frame_ms_bounds"] = delay_bounds(
                    matched["chrome_receive_ms"] - rtp_at, bounds)
            if matched["chrome_receive_ms"] is not None and pacer_out is not None:
                matched["pacer_to_complete_browser_frame_ms_bounds"] = delay_bounds(
                    matched["chrome_receive_ms"] - pacer_out, bounds)
        if matched["chrome_receive_ms"] is not None and rtp_at is not None:
            matched["combined_transport_ms"] = (
                (matched["chrome_receive_ms"] - event["at"]) -
                (rtp_at - receipt["receiveMonoMs"])
            )
            if pacer_out is not None:
                matched["combined_after_pacer_ms"] = (
                    (matched["chrome_receive_ms"] - event["at"]) -
                    (pacer_out - receipt["receiveMonoMs"])
                )
        if args.relay and marker is not None:
            matched["relay_forwarding"] = relay_delay(args.relay, {marker})
        # Keep adjacent intervals for the same command and marker. The two network
        # legs are a residual of local elapsed times, without subtracting clock epochs.
        selected = stamps["selected"]
        received = matched["chrome_receive_ms"]
        if (selected is not None and rtp_at is not None and pacer_out is not None
                and received is not None and presentation is not None
                and receipt["receiveMonoMs"] <= selected <= rtp_at <= pacer_out
                and event["eventAt"] <= event["at"] <= received <= presentation):
            matched["reaction_budget_ms"] = {
                "browser_event_to_send": event["at"] - event["eventAt"],
                "windows_receive_to_reaction_selection": selected - receipt["receiveMonoMs"],
                "reaction_selection_to_rtp_marker": rtp_at - selected,
                "rtp_marker_to_pacer_output": pacer_out - rtp_at,
                "combined_cross_host_legs": matched["combined_after_pacer_ms"],
                "chrome_receive_to_expected_display": presentation - received,
            }
        exact.append(matched)
    if reaction_commands:
        output["reaction_correlation"] = {
            "commands": len(reaction_commands),
            "windows_receipts": len(windows_receipts),
            "accepted_commands": len(accepted_commands),
            "matched_local_frames": len({row["seq"] for row in exact}),
            "matched_presentations": len({row["seq"] for row in exact if row["event_to_same_frame_ms"] is not None}),
        }
        output["first_presented_reaction_latency"] = distribution(shown_reactions)
    if exact:
        output["exact_reaction_frames"] = exact
        if pixels:
            output["visual_threshold_sensitivity"] = visual_threshold_sensitivity(pixels, exact, windows)
        output["exact_windows_reaction_stages"] = {
            name: distribution(row["windows_reaction_stages_ms"][name] for row in exact
                               if name in row["windows_reaction_stages_ms"])
            for name in sorted(set().union(*(row["windows_reaction_stages_ms"] for row in exact)))
        }
        for name in ("rtp_marker_to_pacer_input_ms", "pacer_marker_residence_ms"):
            output[name] = distribution(row[name] for row in exact if name in row)
        output["exact_visible_latency"] = distribution(
            row["event_to_same_frame_ms"] for row in exact if row["event_to_same_frame_ms"] is not None
        )
        output["exact_combined_transport"] = distribution(
            row["combined_transport_ms"] for row in exact if "combined_transport_ms" in row
        )
        output["exact_combined_after_pacer"] = distribution(
            row["combined_after_pacer_ms"] for row in exact if "combined_after_pacer_ms" in row
        )
        budgets = [row["reaction_budget_ms"] for row in exact if "reaction_budget_ms" in row]
        if budgets:
            output["exact_reaction_stage_distributions"] = {
                stage: distribution(budget[stage] for budget in budgets) for stage in budgets[0]
            }
    if levels := native["trace_encoded_queue_level"]:
        output["encoded_queue_buffers_before_push"] = dict(sorted(Counter(map(int, levels)).items()))
    if levels := native["appsrc_level"]:
        output["appsrc_buffers_after_pop"] = dict(sorted(Counter(levels).items()))
    if gcc := native["trace_gcc"]:
        output["gcc_rate_kbps"] = {name: [round(value / divisor, 2) for value in sorted(set(values))]
                                   for (name, divisor), values in zip(
                                       (("estimate", 1000), ("ceiling", 1000), ("encoder_property", 1)), zip(*gcc))}
    encoded = native["encoded_bytes"]
    if len(encoded) > 1 and encoded[-1][0] > encoded[0][0]:
        output["encoded_kbps_tail"] = round(sum(size for _, size in encoded[1:]) * 8 /
                                           (encoded[-1][0] - encoded[0][0]), 2)
    wire = native["trace_transport_octets"]
    if len(wire) > 1 and wire[-1][0] > wire[0][0]:
        output["rtp_kbps_tail"] = {
            name: round(8 * (wire[-1][index] - wire[0][index]) / (wire[-1][0] - wire[0][0]), 2)
            for index, name in enumerate(("packetizer", "pacer"), 1)
        }
    pacer_levels = [max(0, row[3] - row[2]) for row in wire if len(row) == 4]
    if pacer_levels:
        output["pacer_sampled_backlog"] = distribution(pacer_levels, "bytes")
    cpu = native["trace_sender_cpu"]
    if len(cpu) > 1 and cpu[-1][0] > cpu[0][0]:
        output["sender_cpu_one_core_percent"] = round(
            100 * (cpu[-1][1] - cpu[0][1]) / (cpu[-1][0] - cpu[0][0]), 2)
    fec = native["trace_ulp_fec"]
    if len(fec) > 1 and fec[-1][0] > fec[0][0]:
        output["ulp_fec_before_red"] = {
            "packets": fec[-1][1] - fec[0][1],
            "kbps": round(8 * (fec[-1][2] - fec[0][2]) / (fec[-1][0] - fec[0][0]), 2),
        }
        first, last = fec[0], fec[-1]
        if len(last) >= 5 and last[3] >= 0:
            output["ulp_fec_before_red"].update(configured_percent=last[3], important_percent=last[4])
        if len(first) == len(last) == 7:
            for field, index, total_index in (("packet_share_percent", 1, 5), ("byte_share_percent", 2, 6)):
                total = last[total_index] - first[total_index]
                if total > 0:
                    output["ulp_fec_before_red"][field] = round(100 * (last[index] - first[index]) / total, 2)
    mix = native["trace_pacer_mix"]
    if len(mix) > 1:
        start, start_padding, start_types = mix[0]
        end, end_padding, end_types = mix[-1]
        if end > start:
            output["pacer_rtp_mix_kbps"] = {
                "payload_types": {kind: round(8 * (size - start_types.get(kind, 0)) / (end - start), 2)
                                  for kind, size in end_types.items()},
                "packets_with_padding_flag": round(8 * (end_padding - start_padding) / (end - start), 2),
            }
    if clock := native["trace_whip_clock_ms"]:
        output["whip_video_clocksync"] = distribution(clock)
    if declared := native["trace_pipeline_latency"]:
        live, minimum, maximum = declared
        output["pipeline_latency_query"] = {
            "live": bool(live), "minimum_ms": minimum / 1e6,
            "maximum_ms": maximum / 1e6 if maximum != 2**64 - 1 else None,
        }
    if ages := native["wasapi_pts_age_ms"]:
        output["wasapi_running_time_minus_pts"] = distribution(ages)
    if configured := native["trace_audio_source_latency"]:
        output["wasapi_ring_buffer_ms"] = {
            "capacity": configured[0] / 1000, "read_period": configured[1] / 1000,
        }
    for source in ("whip", "video_pay_in"):
        output[source + "_to_rtp"] = distribution(
            stages["trace_rtp"][rtp_by_pts[pts]] - at
            for pts, at in stages["trace_" + source].items()
            if pts in rtp_by_pts and stages["trace_rtp"][rtp_by_pts[pts]] >= at
        )
    for label in ("rtp", "audio_rtp"):
        stamps = sorted(stages["trace_" + label].values())
        if len(stamps) > 1:
            output[label + "_gap"] = distribution(after - before for before, after in zip(stamps, stamps[1:]))
    pacer_in, pacer_out = stages["trace_pacer_in"], stages["trace_pacer_out"]
    output["selected_frame_to_pacer_output"] = distribution(
        pacer_out[rtp_by_pts[pts]] - at
        for pts, at in stages["trace_selected"].items()
        if pts in rtp_by_pts and rtp_by_pts[pts] in pacer_out and pacer_out[rtp_by_pts[pts]] >= at
    )
    output["pacer_marker_delay"] = distribution(
        pacer_out[rtp] - pacer_in[rtp] for rtp in pacer_in.keys() & pacer_out.keys() & stages["trace_rtp"].keys()
        if pacer_out[rtp] >= pacer_in[rtp]
    )
    if "trackTap" in browser:
        output["decoded_track_tap"] = {
            "unique_rtp_frames": len(decoded_track),
            "exact_reactions_to_track_ms": distribution(
                row["event_to_decoded_track_ms"] for row in decoded_reactions
            ),
            "exact_reactions_track_to_expected_display_ms": distribution(
                value for row in decoded_reactions
                if (value := row["decoded_track_to_expected_display_ms"]) is not None
            ),
        }
    if browser.get("trackDraw"):
        drawn = {sample["rtp"]: sample["atMs"] for sample in browser["trackDraw"]}
        output["canvas_trial"] = {
            "unique_submissions": len(drawn),
            "event_to_exact_canvas_submission_ms": distribution(
                drawn[frame["rtp"]] - frame["browser_event_ms"] for frame in exact
                if frame["rtp"] in drawn and drawn[frame["rtp"]] >= frame["browser_send_ms"]
            ),
            "canvas_submission_to_video_expected_display_ms": distribution(
                frame["expectedDisplayAtMs"] - drawn[marker] for marker, frame in by_rtp.items()
                if marker in drawn
            ),
        }
    if args.relay:
        output["relay_forwarding"] = relay_delay(args.relay, by_rtp)
    motion = browser.get("motionFrames", [])
    if motion:
        start, end = motion[0]["at"], motion[-1]["at"]
        bounds = clock_bounds(browser.get("clocks", []), (start + end) / 2)
        output["pixel_motion_browser"] = pixel_rate([(frame["at"], frame["diff"]) for frame in motion])
        if bounds:
            # The common window excludes both uncertain boundaries.
            local_window = [(at, change) for at, change in pixels if start + bounds[1] <= at <= end + bounds[0]]
            output["pixel_motion_dxgi_common_window"] = pixel_rate(local_window)
    print(json.dumps(output, indent=2))


def pixel_rate(samples):
    if len(samples) < 2 or samples[-1][0] <= samples[0][0]:
        return {"samples": len(samples)}
    elapsed = (samples[-1][0] - samples[0][0]) / 1000
    return {"samples": len(samples), "seconds": round(elapsed, 3),
            "changed_fps": round(sum(delta > 0.2 for _, delta in samples[1:]) / elapsed, 2)}


if __name__ == "__main__":
    main()
