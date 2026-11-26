"""Compare browser captures and independent host counters for a QA run."""
import argparse
from bisect import bisect_right
from datetime import datetime
import json
import math
import re
from pathlib import Path


FIELDS = (
    "rttMs", "iceFreshRttMs", "jitterMs", "streamFps", "encodedFps", "encodingMs", "decodingMs", "captureToSendMs",
    "bufferMs", "bitrateMbps", "framePacingMs", "receiveToSubmitSamplesMs",
    "captureToReceiveSamplesMs", "decodeSamplesMs",
    "submitToDisplaySamplesMs", "presentationGapsMs", "callbackDeliverySamplesMs", "statsReadMs",
    "effectiveBufferTargetMs", "minimumBufferMs", "callbackWorkMs", "audioJitterMs", "audioBufferMs",
)


def distribution(values):
    ordered = sorted(n for n in values if type(n) in (int, float) and math.isfinite(n))
    return {f"p{p}": round(ordered[math.ceil(len(ordered) * p / 100) - 1], 2)
            for p in (1, 5, 50, 95, 99, 99.9)} if ordered else None


def read_phase(path, counters, icmp):
    report = json.loads(path.read_text())
    samples = report["samples"]
    screening = report.get("qa", {}).get("screen") is True
    start, end = (datetime.fromisoformat(samples[index]["at"]).timestamp() for index in (0, -1))
    if end - start < (115 if screening else 600) or not all(s.get("transport") == "Direct · UDP" for s in samples):
        raise ValueError(f"{path.name}: phase is short or does not use direct UDP")
    result = {"seconds": round(end - start, 1), "samples": len(samples), "screening": screening}
    if report.get("qa"):
        result["qa"] = report["qa"]
    for field in ("gpu", "codec", "resolution", "decoder", "efficientDecoder", "sentBitrateTarget",
                  "bufferTargetMs", "rttSource"):
        result[field] = sorted({s[field] for s in samples if s.get(field) is not None})
    result["bitrateTransitions"] = [
        {"at": current["at"], "kbps": current["sentBitrateTarget"]}
        for previous, current in zip(samples, samples[1:])
        if previous.get("sentBitrateTarget") is not None and current.get("sentBitrateTarget") is not None
        and previous["sentBitrateTarget"] != current["sentBitrateTarget"]
    ]
    result["reportedLoss"] = distribution(s.get("lossPercent") for s in samples)
    input_path = path.with_name(path.stem + "-input.txt")
    if input_path.is_file():
        inputs = json.loads(input_path.read_text())
        observed = inputs.get("measurementsMs", [])
        result["browserInputToPresentationMs"] = distribution(observed)
        result["unmeasuredInputPulses"] = sum(value is None for value in observed)
    av_path = path.with_name(path.stem + "-av.txt")
    if av_path.is_file():
        offsets = json.loads(av_path.read_text())
        result["syntheticAudioMinusVideoMs"] = distribution(offsets["audioMinusVideoMs"])
        result["pairedAudioVideoPulses"] = len(offsets["audioMinusVideoMs"])
    trace_path = path.with_name(path.stem + "-nvenc-timing.txt")
    if trace_path.is_file():
        lines = trace_path.read_text()
        calls = re.findall(r"^PCG_QA_NVENC_TIMING (nvEnc\w+) (\d+) (\d+) (\d+) (\d+)(?: (-?\d+) (-?\d+))?$",
                           lines, re.M)
        result["nvencCallsAtLeast10Ms"] = {
            "adapterLoaded": "NVENC timing adapter loaded" in lines,
            "tableWrapped": "function table wrapped" in lines,
            "calls": [{"api": name, "wallMs": round((int(end)-int(start))/1e6, 3),
                       "threadCpuMs": round(int(cpu)/1e6, 3), "status": int(status),
                       "voluntaryContextSwitches": int(voluntary) if voluntary not in ("", "-1") else None,
                       "involuntaryContextSwitches": int(involuntary) if involuntary not in ("", "-1") else None}
                      for name, start, end, cpu, status, voluntary, involuntary in calls],
        }
    resource_path = path.with_name(path.stem + "-resources.jsonl")
    if resource_path.is_file():
        resources = [row for line in resource_path.read_text().splitlines()
                     if start <= (row := json.loads(line))["at"] <= end]
        cpu, steal, io_wait = [], [], []
        for previous, current in zip(resources, resources[1:]):
            delta = [b-a for a, b in zip(previous["cpuTicks"][:8], current["cpuTicks"][:8])]
            if sum(delta) > 0:
                cpu.append(100 * (sum(delta) - delta[3] - delta[4] - delta[7]) / sum(delta))
                steal.append(100 * delta[7] / sum(delta))
                io_wait.append(100 * delta[4] / sum(delta))
        gpu = [row["gpuPctEncPctVramMiB"] for row in resources if row["gpuPctEncPctVramMiB"]]
        result["guestResources"] = {
            "samples": len(resources), "vmCpuBusyPercent": distribution(cpu),
            "vmCpuStealPercent": distribution(steal), "vmCpuIoWaitPercent": distribution(io_wait),
            "vmMemoryUsedMiB": distribution((row["memKiB"]["MemTotal"] -
                                             row["memKiB"]["MemAvailable"]) / 1024 for row in resources),
            "gpuBusyPercent": distribution(row[0] for row in gpu),
            "encoderBusyPercent": distribution(row[1] for row in gpu),
            "gpuVramUsedMiB": distribution(row[2] for row in gpu),
            "maxCoreBusyPercent": distribution(max(values) for row in resources
                if (values := [n for n in row.get("cpuCoreBusyPct", []) if n is not None])),
            "diskReadAwaitMs": distribution(values[0] for row in resources
                                            for values in row.get("diskReadWriteAwaitMs", {}).values()),
            "diskWriteAwaitMs": distribution(values[1] for row in resources
                                             for values in row.get("diskReadWriteAwaitMs", {}).values()),
        }
    native = path.with_name("guest-native-frametime.json")
    if native.is_file():
        result["nativeGameTiming"] = json.loads(native.read_text())
    result["callbackSkips"] = sum(s.get("missedCallbacks") or 0 for s in samples)
    result["sameExpectedDisplayTime"] = sum(
        value == 0 for sample in samples for value in sample.get("presentationGapsMs", []))
    for field in FIELDS:
        result[field] = distribution(
            value for s in samples for value in
            (s.get(field, []) if field.endswith("SamplesMs") or field == "presentationGapsMs" else [s.get(field)])
            if field != "presentationGapsMs" or value > 0
        )
    for field in ("freezes", "freezeMs", "dropped", "iceResponsesDelta", "completeRtpFramesDelta", "decodedFramesDelta", "renderedFramesDelta",
                  "presentedFramesDelta", "playbackDroppedDelta", "nackDelta", "pliDelta", "firDelta",
                  "retransmittedPacketsDelta", "discardedPacketsDelta", "keyFramesDecodedDelta"):
        values = [s[field] for s in samples if type(s.get(field)) in (float, int)]
        result[field] = round(sum(values), 1) if values else None
    rtts = [ms for at, ms in icmp if start <= at <= end]
    result["wanIcmpRttMs"] = distribution(rtts)
    capture_stem = "auto-15" if path.stem.startswith("pacing-") else path.stem
    shaping_log = path.with_name(capture_stem + "-network-spikes.jsonl")
    if shaping_log.is_file():
        steps = [row for line in shaping_log.read_text().splitlines()
                 if "directionDelay" in (row := json.loads(line))]
        times = [row["at"] for row in steps]
        phases = {}
        for previous, current in zip(samples, samples[1:]):
            first, last = [bisect_right(times, datetime.fromisoformat(row["at"]).timestamp()) - 1
                           for row in (previous, current)]
            if first != last or last < 0:
                phase = "transition"
            elif steps[last].get("uplinkLimitMbps"):
                phase = "capacity-12mbps"
            else:
                phase = steps[last]["directionDelay"]
            phases.setdefault(phase, []).append(current)
        result["shapingPhases"] = {
            phase: {"samples": len(group), "rttMs": distribution(row.get("rttMs") for row in group),
                    "bitrateMbps": distribution(row.get("bitrateMbps") for row in group),
                    "freezes": sum(row.get("freezes") or 0 for row in group),
                    "freezeMs": round(sum(row.get("freezeMs") or 0 for row in group), 2)}
            for phase, group in sorted(phases.items())
        }

    def ice_rows(suffix):
        capture = path.with_name(capture_stem + suffix)
        return [row for line in capture.read_text().splitlines()
                if start <= (row := json.loads(line))["at"] <= end] if capture.is_file() else []

    edge = ice_rows("-ice-edge.jsonl")
    browser_edge = ice_rows("-ice-browser.jsonl")
    if edge:
        result["rigIceResidenceMs"] = distribution(row["rigResidenceMs"] for row in edge)
        result["rigIceResponses"] = len(edge)
        result["rigIceResidenceMaxMs"] = max(row["rigResidenceMs"] for row in edge)
    if browser_edge:
        result["browserIceWireRttMs"] = distribution(row["browserWireRttMs"] for row in browser_edge)
        result["browserIceResponses"] = len(browser_edge)
        result["browserIceWireMaxMs"] = max(row["browserWireRttMs"] for row in browser_edge)
        hardware = {row["pair"]: row["rigResidenceMs"] for row in edge if row.get("pair")}
        paired = [(row["browserWireRttMs"], hardware[row["pair"]]) for row in browser_edge
                  if row["pair"] in hardware and row["browserWireRttMs"] >= hardware[row["pair"]]]
        result["pairedWireRttOutsideRigMs"] = distribution(wire - residence for wire, residence in paired)
        result["pairedWireRttResponses"] = len(paired)
        if paired:
            wire, residence = max(paired)
            result["highestPairedRtt"] = {"browserWireMs": wire, "rigResidenceMs": residence,
                                           "outsideRigMs": round(wire - residence, 3)}
    def rtp_rows(suffix):
        capture = path.with_name(capture_stem + suffix)
        return [row for line in capture.read_text().splitlines()
                if start <= (row := json.loads(line))["at"] <= end] if capture.is_file() else []

    egress, ingress = rtp_rows("-rtp-edge.jsonl"), rtp_rows("-rtp-browser.jsonl")
    timeline = {row[0]: row for s in samples for row in s.get("rtpFrameTimeline", [])}
    video_ssrc = report.get("qa", {}).get("ice", {}).get("videoSsrc")
    if video_ssrc is not None and all("ssrc" in row for row in egress + ingress):
        egress = [row for row in egress if row["ssrc"] == video_ssrc]
        ingress = [row for row in ingress if row["ssrc"] == video_ssrc]
    source = [row for row in rtp_rows("-rtp-source.jsonl") if row.get("ssrc") == video_ssrc]
    if source and egress:
        def marker(row):
            return row["rtpId"], row["sequence"]
        order = {key: index for index, key in enumerate(dict.fromkeys(map(marker, source)))}
        matched = [order[key] for key in dict.fromkeys(map(marker, egress)) if key in order]
        highest = -1
        inversions = 0
        for index in matched:
            inversions += index < highest
            highest = max(highest, index)
        result["preNetemMarkers"] = {"matched": len(matched), "arrivedBehindEarlierMarker": inversions}
    if egress and ingress:
        def sequence_delta(rows):
            streams = {}
            for row in rows:
                if "ssrc" not in row:
                    continue
                data = streams.setdefault(row["ssrc"], [row, row])
                data[1] = row
            return {key: sum(end[key] - begin[key] for begin, end in streams.values())
                    for key in ("outOfOrderPackets", "forwardSequenceHoles")} if streams else None

        timing_legs = [row["videoTimingMs"] for row in egress if "videoTimingMs" in row]
        received = {(row["rtpId"], row["sequence"]): row["at"] for row in reversed(ingress)}
        matched_frames = {}
        packetizer_stamps = {}
        for row in egress:
            key = row["rtpId"], row["sequence"]
            if key in received and row["rtpId"] not in matched_frames:
                matched_frames[row["rtpId"]] = row["at"], received[key]
                if "absSendTime24" in row:
                    packetizer_stamps[row["rtpId"]] = row["absSendTime24"]
        presented = sorted((row for row in timeline.values()
                            if row[0] in matched_frames and row[4] is not None),
                           key=lambda row: row[4])
        ordered = sorted(matched_frames.values())
        gaps = [(1000 * (b[0] - a[0]), 1000 * (b[1] - a[1])) for a, b in zip(ordered, ordered[1:])]
        presentation_stalls = []
        for before, after in zip(presented, presented[1:]):
            gap = after[4] - before[4]
            if gap < 150:
                continue
            tx1, rx1 = matched_frames[before[0]]
            tx2, rx2 = matched_frames[after[0]]
            rtp_delta = (after[0] - before[0]) & 0xffffffff
            capture_interval = round(rtp_delta / 90, 2) if rtp_delta < 90_000 * 10 else None
            edge_gap = (tx2-tx1)*1000
            event = {"presentationMs": round(gap, 2), "rigEgressMs": round(edge_gap, 2),
                                        "clientIngressMs": round((rx2-rx1)*1000, 2),
                                        "captureRtpIntervalMs": capture_interval,
                                        "rtpIds": [before[0], after[0]]}
            if all(type(row[index]) in (int, float) and math.isfinite(row[index])
                   for row in (before, after) for index in (1, 2, 3, 4)):
                event["browser"] = {
                    "receiveIntervalMs": round(after[1] - before[1], 2),
                    "submitIntervalMs": round(after[3] - before[3], 2),
                    "processingDurationMs": [round(row[2], 2) for row in (before, after)],
                    "receiveToSubmitMs": [round(row[3] - row[1], 2) for row in (before, after)],
                    "submitToExpectedDisplayMs": [round(row[4] - row[3], 2) for row in (before, after)],
                }
            if (report.get("qa", {}).get("engine") == "rust-1af613f"
                    and before[0] in packetizer_stamps and after[0] in packetizer_stamps):
                ticks = (packetizer_stamps[after[0]] - packetizer_stamps[before[0]]) & 0xffffff
                if ticks < 10 * (1 << 18):
                    interval = ticks * 1000 / (1 << 18)
                    event["nativeSenderStampIntervalMs"] = round(interval, 2)
                    event["nativeSenderStampToWireGapGrowthMs"] = round(edge_gap-interval, 2)
            event["consecutivePresentedFrames"] = (
                after[5] == before[5] + 1
                if len(before) >= 6 and len(after) >= 6
                and before[5] is not None and after[5] is not None else None
            )
            presentation_stalls.append(event)
        result["rtpJoined"] = {
            "matchedMarkerTimestamps": len(matched_frames),
            "edgeSequence": sequence_delta(egress),
            "clientSequence": sequence_delta(ingress),
            "withAbsSendTime": len(packetizer_stamps),
            "withPresentationCallback": len(presented),
            "edgeGapCounts": {str(limit): sum(tx >= limit for tx, _ in gaps)
                              for limit in (80, 150, 180, 200)},
            "matchedCallbackGapsAtLeast150Ms": len(presentation_stalls),
            "consecutivePresentationGapsAtLeast150Ms": (
                sum(event["consecutivePresentedFrames"] is True for event in presentation_stalls)
                if any(len(row) >= 6 and row[5] is not None for row in presented) else None
            ),
            "largestMatchedPresentationStalls": sorted(
                presentation_stalls, key=lambda entry: entry["presentationMs"], reverse=True)[:10],
            "edgeIntervalMs": distribution(tx for tx, _ in gaps),
            "clientIntervalMs": distribution(rx for _, rx in gaps),
            "intervalExpansionMs": distribution(rx - tx for tx, rx in gaps),
            "edgePacketTrainMs": distribution((row["at"]-row["firstAt"])*1000
                                                for row in egress if row.get("packets", 0) > 1),
            "clientPacketTrainMs": distribution((row["at"]-row["firstAt"])*1000
                                                  for row in ingress if row.get("packets", 0) > 1),
            "negotiatedTimingFrames": len(timing_legs),
            "rtpEncodeDurationMs": distribution(end-start for start, end, _ in timing_legs),
            "rtpEncodeEndToPacketizedMs": distribution(packed-end for _, end, packed in timing_legs),
            "browserReceiveToPresentationMs": distribution(
                row[4] - row[1] for row in presented if row[4] is not None and row[1] is not None),
            "browserDecodeMs": distribution(row[2] for row in presented),
        }
    result["rttAbove40"] = sum((s.get("rttMs") or 0) > 40 for s in samples)
    result["freezeWindows"] = [
        {key: s.get(key) for key in ("at", "freezes", "freezeMs", "rttMs", "jitterMs",
                                    "encodedFps", "streamFps", "lossPercent", "captureToSendMs",
                                    "nackDelta", "pliDelta", "retransmittedPacketsDelta",
                                    "discardedPacketsDelta", "keyFramesDecodedDelta")}
        for s in samples if (s.get("freezes") or 0) > 0
    ]
    result["sub55EncodedWithRttUnder30"] = sum(
        s.get("encodedFps") is not None and s["encodedFps"] < 55
        and s.get("rttMs") is not None and s["rttMs"] <= 30 for s in samples
    )
    selected = [row for row in counters if start <= row["at"] <= end]
    if selected:
        result["host"] = {name: {key: selected[-1][name][key] - selected[0][name][key]
                                 for key in selected[0][name]}
                          for name in ("interface", "udp")}
        waits = []
        for before, after in zip(selected, selected[1:]):
            first, second = before["qemuVcpuThreads"], after["qemuVcpuThreads"]
            if not first or not second or set(first) != set(second):
                continue
            run = sum(second[k]["runNs"] - first[k]["runNs"] for k in first)
            wait = sum(second[k]["waitNs"] - first[k]["waitNs"] for k in first)
            if run >= 0 and wait >= 0 and run + wait:
                waits.append(100 * wait / (run + wait))
        result["host"]["vcpuRunnableTimeWaitingPercent"] = distribution(waits)
        shaping = [row["shaping"] for row in selected if row.get("shaping")]
        if shaping:
            result["host"]["isolatedNetem"] = {
                dev: {key: shaping[-1][dev][key] - shaping[0][dev][key]
                      for key in ("packets", "drops")
                      if all(type(s[dev][key]) is int for s in (shaping[0], shaping[-1]))}
                for dev in shaping[0].keys() & shaping[-1].keys()
            }
            result["host"]["isolatedNetemQueues"] = {
                dev: {key: distribution(row.get(dev, {}).get(key) for row in shaping)
                      for key in ("backlog", "qlen")}
                for dev in result["host"]["isolatedNetem"]
            }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    with (args.directory / "rig4-counters.jsonl").open() as rows:
        host = [json.loads(line) for line in rows if line.endswith("\n")]
    icmp = []
    log = args.directory / "wan-icmp.log"
    if log.is_file():
        for match in re.finditer(r"^\[([0-9.]+)\].* time=([0-9.]+) ms", log.read_text(), re.M):
            icmp.append(tuple(map(float, match.groups())))
    report = {path.stem: read_phase(path, host, icmp)
              for path in sorted(args.directory.glob("*.json"))
              if path.name != "guest-native-frametime.json"}
    if not report:
        parser.error("No complete browser capture found")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
