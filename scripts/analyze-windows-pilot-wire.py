"""Summarize an outbound QA UDP capture without decrypting SRTP."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import median
import subprocess


STUN_COOKIE = bytes.fromhex("2112a442")


def classify(header):
    if len(header) >= 8 and header[4:8] == STUN_COOKIE:
        return "stun"
    if len(header) >= 3 and 20 <= header[0] <= 63 and header[1] in (0xfe, 0x03):
        return "dtls"
    if len(header) >= 2 and header[0] >> 6 == 2:
        if 192 <= header[1] <= 223:
            return "srtcp"
        if len(header) >= 12:
            return f"srtp_pt_{header[1] & 127}"
    return "other"


def timing_summary(samples):
    ordered = sorted(samples)
    if not ordered:
        return {"samples": 0}
    return {
        "samples": len(ordered),
        "median_ms": round(median(ordered), 2),
        "p95_ms": round(ordered[math.ceil(.95 * len(ordered)) - 1], 2),
        "p99_ms": round(ordered[math.ceil(.99 * len(ordered)) - 1], 2),
    }


def analyze(records, video_payload_type=None, markers=None):
    counts, udp_bytes = Counter(), Counter()
    seen = set()
    first = last = None
    duplicates = padding = ip_octets = 0
    frame_starts, last_marker = {}, {}
    assembly_spans, marker_intervals = [], []
    video_category = f"srtp_pt_{video_payload_type}"
    for line in records:
        timestamp, ip_length, udp_length, payload = line.rstrip("\n").split("\t")
        if not payload:
            continue
        header = bytes.fromhex(payload.replace(":", ""))
        category = classify(header)
        at = float(timestamp)
        first = at if first is None else first
        last = at
        ip_octets += int(ip_length)
        counts[category] += 1
        udp_bytes[category] += int(udp_length) - 8
        if category.startswith("srtp_"):
            key = header[2:12]
            duplicate = key in seen
            duplicates += duplicate
            seen.add(key)
            padding += bool(header[0] & 32)
            if category == video_category and not duplicate:
                ssrc = header[8:12]
                frame = (ssrc, header[4:8])
                frame_starts.setdefault(frame, at)
                if header[1] & 128:
                    if markers is not None:
                        markers.setdefault(int.from_bytes(header[4:8], "big"), timestamp)
                    assembly_spans.append((at - frame_starts.pop(frame)) * 1000)
                    if ssrc in last_marker:
                        marker_intervals.append((at - last_marker[ssrc]) * 1000)
                    last_marker[ssrc] = at
    if first is None or last <= first:
        raise ValueError("Capture needs at least two outbound UDP packets")
    elapsed = last - first
    result = {
        "seconds": round(elapsed, 3),
        "ipv4_mbps": round(ip_octets * 8e-6 / elapsed, 3),
        "srtp_duplicate_headers": duplicates,
        "srtp_packets_with_padding_flag": padding,
        "categories": {kind: {"packets": count, "udp_payload_mbps": round(udp_bytes[kind] * 8e-6 / elapsed, 3)}
                       for kind, count in sorted(counts.items())},
    }
    if video_payload_type is not None:
        result["video_wire_timing"] = {
            "payload_type": video_payload_type,
            "first_packet_to_marker": timing_summary(assembly_spans),
            "marker_interval": timing_summary(marker_intervals),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("--filter", default="ip && udp", help="Wireshark display filter selecting the outbound flow")
    parser.add_argument("--video-payload-type", type=int, choices=range(128), metavar="PT",
                        help="Negotiated video or RED RTP payload type for packet timing")
    parser.add_argument("--markers", type=Path, help="Write RTP marker timestamps for one video flow")
    args = parser.parse_args()
    if args.markers and args.video_payload_type is None:
        parser.error("--markers requires --video-payload-type")
    command = ["tshark", "-n", "-r", args.capture, "-Y", args.filter, "-T", "fields"]
    for field in ("frame.time_epoch", "ip.len", "udp.length", "udp.payload"):
        command.extend(("-e", field))
    markers = {} if args.markers else None
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as capture:
        result = analyze(capture.stdout, args.video_payload_type, markers)
        if capture.wait():
            parser.error("Could not read the UDP capture")
    if args.markers:
        args.markers.write_text(json.dumps(markers))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
