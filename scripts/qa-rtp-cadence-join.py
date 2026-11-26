"""Attribute browser cadence gaps using matching RTP headers and local clock intervals."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median


def frame_packets(path, ssrc, payload):
    frames = defaultdict(dict)
    duplicates = 0
    for line in path.open():
        packet = json.loads(line)
        if packet["ssrc"] != ssrc or packet["payloadType"] != payload:
            continue
        frame = frames[packet["rtpId"]]
        if packet["sequence"] in frame:
            duplicates += 1
        frame.setdefault(packet["sequence"], (packet["at"], packet["marker"]))
    return frames, duplicates


def contiguous(sequences, marker):
    return all((marker - offset) % 65536 in sequences for offset in range(len(sequences)))


def match_frames(tx, rx):
    result = {}
    boundary_markers = defaultdict(list)
    for rtp, packets in tx.items():
        for seq, (at, mark) in packets.items():
            if mark:
                boundary_markers[seq].append((rtp, at))
    for rtp_id in tx.keys() & rx.keys():
        before, after = tx[rtp_id], rx[rtp_id]
        markers = [seq for seq, (_, mark) in before.items() if mark]
        if not before.keys() <= after.keys() or len(markers) != 1:
            continue
        marker = markers[0]
        if not contiguous(before, marker) or not after[marker][1]:
            continue
        sent = [at for at, _ in before.values()]
        first_sent = min(sent)
        preceding = (marker - len(before)) % 65536
        if not any(rtp != rtp_id and 0 <= first_sent - at <= 2
                   for rtp, at in boundary_markers.get(preceding, ())):
            continue
        arrived = [after[seq][0] for seq in before]
        result[rtp_id] = {
            "tx_first": min(sent), "tx_last": max(sent), "rx_first": min(arrived),
            "rx_last": max(arrived), "rx_marker": after[marker][0],
        }
    return result


def summaries(buckets):
    return {key: {"medianMs": round(median(values), 3),
                  "maxMs": round(max(values), 3), "n": len(values)}
            for key, values in buckets.items() if values}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", type=Path)
    parser.add_argument("tx", type=Path)
    parser.add_argument("rx", type=Path)
    parser.add_argument("--tap", type=Path, help="Optional sender TAP capture before host uplink")
    parser.add_argument("--ssrc", type=int, required=True)
    parser.add_argument("--payload", type=int, required=True)
    args = parser.parse_args()
    tx, tx_duplicates = frame_packets(args.tx, args.ssrc, args.payload)
    rx, rx_duplicates = frame_packets(args.rx, args.ssrc, args.payload)
    joined = match_frames(tx, rx)
    tap_frames = {}
    if args.tap:
        tap, _ = frame_packets(args.tap, args.ssrc, args.payload)
        tap_frames = match_frames(tap, tx)
    report = json.loads(args.browser.read_text())
    records = [(sample.get("frameClockOriginMs"), frame)
               for sample in report["samples"] for frame in sample.get("rtpFrameTimeline", [])]
    stages = Counter()
    intervals = defaultdict(list)
    for (source, a), (target, b) in zip(records, records[1:]):
        if source != target or any(x is None for x in (a[4], b[4], a[5], b[5])) or b[5] - a[5] != 1:
            continue
        presented = b[4] - a[4]
        if presented < 50:
            continue
        if a[0] not in joined or b[0] not in joined:
            stages["unmatchedOrRecovery"] += 1
            continue
        left, right = joined[a[0]], joined[b[0]]
        gaps = {key: (right[key] - left[key]) * 1000 for key in left}
        if any(gaps[k] <= 0 for k in ("tx_last", "rx_last")):
            stages["nonmonotonicCapture"] += 1
            continue
        if a[0] in tap_frames and b[0] in tap_frames:
            gaps["senderTapLast"] = 1000 * (tap_frames[b[0]]["tx_last"] - tap_frames[a[0]]["tx_last"])
        gaps["presentation"] = presented
        gaps["mediaRtp"] = ((b[0] - a[0]) % (1 << 32)) / 90
        if a[3] is not None and b[3] is not None:
            gaps["browserSubmit"] = b[3] - a[3]
        if a[1] is not None and b[1] is not None:
            gaps["browserReceive"] = b[1] - a[1]
        if 50 <= gaps["mediaRtp"] < 2000 and gaps["tx_first"] >= 50:
            stage = "presentInMediaTimeline"
        elif gaps.get("senderTapLast", 0) >= 50 and gaps["tx_last"] >= 50:
            stage = "presentAtSenderTap"
        elif 0 < gaps.get("senderTapLast", 0) < 50 and gaps["tx_last"] >= 50:
            stage = "appearsBetweenTapAndUplink"
        elif gaps["tx_first"] >= 50:
            stage = "presentBeforeSenderEgress"
        elif gaps["tx_last"] >= 50:
            stage = "appearsDuringSenderEgress"
        elif gaps["rx_last"] >= 50:
            stage = "appearsBetweenCapturePoints"
        elif gaps.get("browserReceive", 0) >= 50:
            stage = "appearsAfterReceiverCapture"
        elif gaps.get("browserSubmit", 0) >= 50:
            stage = "appearsBeforeCompositorSubmission"
        elif "browserSubmit" in gaps and "browserReceive" in gaps:
            stage = "appearsAfterCompositorSubmission"
        else:
            stage = "undeterminedAfterCapture"
        stages[stage] += 1
        for key, value in gaps.items():
            intervals[key].append(value)
        intervals["rxMarkerToLast"].append(max(0, (right["rx_last"] - right["rx_marker"]) * 1000))
    print(json.dumps({
        "txFrames": len(tx), "rxFrames": len(rx), "matchingCompleteFrames": len(joined),
        "duplicatePrimaryPackets": {"tx": tx_duplicates, "rx": rx_duplicates},
        "tapMatchedFrames": len(tap_frames) if args.tap else None,
        "gapsAtLeast50Ms": dict(stages), "matchedGapIntervals": summaries(intervals),
        "captureCaveat": "Software timestamps. Missing or RTX-repaired primary packets are excluded. "
                         "No absolute difference between host clocks is used."
    }, indent=2))


if __name__ == "__main__":
    main()
