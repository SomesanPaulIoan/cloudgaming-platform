#!/usr/bin/env python3
"""Compare standard Chrome WebRTC-Internals JSON dumps without exporting identifiers."""
import argparse
from collections import defaultdict
from datetime import datetime
import gzip
import json
import math
from pathlib import Path
import re
from statistics import median

COUNTERS = (
    "bytesReceived", "packetsReceived", "packetsLost", "framesReceived", "framesDecoded",
    "framesDropped", "freezeCount", "totalFreezesDuration", "nackCount", "pliCount",
    "firCount", "fecPacketsReceived", "fecPacketsDiscarded", "retransmittedPacketsReceived",
    "retransmittedBytesReceived", "jitterBufferEmittedCount", "jitterBufferDelay",
    "jitterBufferTargetDelay", "jitterBufferMinimumDelay", "totalDecodeTime",
)
GAUGES = ("jitter", "framesPerSecond", "frameWidth", "frameHeight")
SAFE_FMTP = {"apt", "profile-level-id", "packetization-mode", "level-asymmetry-allowed",
             "profile-id", "profile", "level-idx", "tier", "minptime", "useinbandfec",
             "stereo", "sprop-stereo", "usedtx", "maxplaybackrate", "maxaveragebitrate"}
KNOWN_EXTENSIONS = {
    "urn:ietf:params:rtp-hdrext:sdes:mid", "urn:ietf:params:rtp-hdrext:sdes:rtp-stream-id",
    "urn:ietf:params:rtp-hdrext:sdes:repaired-rtp-stream-id",
    "http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time",
    "http://www.webrtc.org/experiments/rtp-hdrext/abs-capture-time",
    "http://www.webrtc.org/experiments/rtp-hdrext/playout-delay",
    "http://www.webrtc.org/experiments/rtp-hdrext/video-timing",
    "http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01",
    "urn:ietf:params:rtp-hdrext:ssrc-audio-level", "urn:3gpp:video-orientation",
}
CODECS = {"h264", "h265", "av1", "vp8", "vp9", "opus", "pcmu", "pcma",
          "rtx", "red", "ulpfec", "flexfec-03", "g722", "telephone-event",
          "multiopus", "cn"}


def decoded(value):
    return json.loads(value) if isinstance(value, str) else value


def fmtp(text):
    output = {}
    for item in text.split(";"):
        key, _, val = item.strip().partition("=")
        if key in SAFE_FMTP and re.fullmatch(r"[a-fA-F0-9]{1,12}", val.strip()):
            output[key] = val.strip()
    return output


def sdp_summary(sdp):
    media = []
    for line in sdp.splitlines():
        line = line.strip()
        if line.startswith("m="):
            words = line[2:].split()
            kind = words[0] if words and words[0] in ("audio", "video", "application") else "other"
            media.append({"kind": kind, "active": len(words) > 1 and words[1] != "0",
                          "direction": "sendrecv", "codecs": {}, "extensions": [], "feedback": []})
        if not media:
            continue
        section = media[-1]
        if line in ("a=sendrecv", "a=sendonly", "a=recvonly", "a=inactive"):
            section["direction"] = line[2:]
        match = re.fullmatch(r"a=rtpmap:(\d{1,3}) ([^/\s]+)/(\d{1,6})(?:/(\d{1,2}))?", line)
        if match:
            pt, name, clock, channels = match.groups()
            section["codecs"].setdefault(pt, {}).update(
                name=name.lower() if name.lower() in CODECS else "other",
                clockHz=int(clock), channels=int(channels) if channels else None)
        match = re.fullmatch(r"a=fmtp:(\d{1,3}) (.*)", line)
        if match:
            section["codecs"].setdefault(match[1], {})["parameters"] = fmtp(match[2])
        match = re.fullmatch(r"a=extmap:(\d{1,3})(?:/\w+)? (\S+)(?: .*)?", line)
        if match:
            section["extensions"].append({"id": int(match[1]),
                                          "uri": match[2] if match[2] in KNOWN_EXTENSIONS else "other"})
        match = re.fullmatch(r"a=rtcp-fb:(\*|\d{1,3}) (nack(?: pli)?|ccm fir|transport-cc|goog-remb)", line)
        if match:
            section["feedback"].append(list(match.groups()))
    for section in media:
        names = {codec.get("name") for codec in section["codecs"].values()}
        section["repairAdvertised"] = {"rtx": "rtx" in names,
            "fec": sorted(names & {"ulpfec", "flexfec-03"}),
            "red": "red" in names}
    return media


def descriptions(peer):
    output = {}
    for event in peer.get("updateLog", []):
        name = event.get("type")
        if name not in ("setLocalDescription", "setRemoteDescription"):
            continue
        value = event.get("value")
        if isinstance(value, str):
            try:
                value = decoded(value)
            except ValueError:
                match = re.match(r"(?:type:\s*(offer|answer)[,\s]+)?sdp:\s*(v=0[\s\S]*)", value)
                if match:
                    value = {"type": match[1], "sdp": match[2]}
        if isinstance(value, dict) and value.get("type") in ("offer", "answer") and isinstance(value.get("sdp"), str):
            output[f"{name}-{value['type']}"] = sdp_summary(value["sdp"])
    return output


def timestamp(value):
    if isinstance(value, (float, int)):
        return value / 1000
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (ValueError, TypeError):
        return None
    return result if math.isfinite(result) else None


def timeline(series):
    if not series:
        return [], [], "absent"
    values = decoded(series.get("values", []))
    times = series.get("timestamps")
    if times is not None:
        times = [timestamp(value) for value in decoded(times)]
        if len(times) == len(values):
            return values, times, "per-sample"
    try:
        start, end = timestamp(series["startTime"]), timestamp(series["endTime"])
    except (KeyError, TypeError, ValueError):
        return values, [], "absent"
    return values, [start + (end - start) * i / max(len(values) - 1, 1)
                    for i in range(len(values))], "estimated" if len(values) > 2 else "endpoints"


def intervals(series, signed=False):
    raw, times, precision = timeline(series)
    values = list(map(number, raw))
    for a, b, t0, t1 in zip(values, values[1:], times, times[1:]):
        if a is None or b is None or t1 <= t0 or (not signed and b < a):
            continue
        yield (round(t0, 6), round(t1, 6)), b - a, precision


def rate_summary(series, signed=False):
    rows = list(intervals(series, signed))
    if not rows:
        return None
    elapsed = sum(b - a for (a, b), _, _ in rows)
    total = sum(value for _, value, _ in rows)
    return {"delta": total, "sampledSeconds": round(elapsed, 3), "perSecond": round(total / elapsed, 4),
            "timing": rows[0][2]}


def unit_delay(numerator, denominator):
    # Match interval boundaries before dividing. Omitted or reset series must
    # not pair durations from one interval with counts from another.
    a = {window: value for window, value, _ in intervals(numerator)}
    b = {window: value for window, value, _ in intervals(denominator)}
    keys = [key for key in a.keys() & b.keys() if b[key] > 0]
    return round(1000 * sum(a[key] for key in keys) / sum(b[key] for key in keys), 4) if keys else None


def values(series):
    return timeline(series)[0]


def last(group, key):
    sequence = values(group.get(key))
    return sequence[-1] if sequence else None


def gauge(series, scale=1):
    items = sorted(v * scale for item in values(series) if (v := number(item)) is not None)
    return {"median": round(median(items), 4), "p95": round(items[math.ceil(.95 * len(items)) - 1], 4)} if items else None


def safe_choice(value, choices):
    return value if value in choices else None


def analyze_peer(peer):
    groups = defaultdict(dict)
    by_type = defaultdict(list)
    for key, series in peer.get("stats", {}).items():
        if "-" not in key or not isinstance(series, dict):
            continue
        group, field = key.rsplit("-", 1)
        if group not in groups:
            by_type[series.get("statsType")].append(group)
        groups[group][field] = series
    selected = list(dict.fromkeys(pair for name in by_type["transport"]
                                  for pair in values(groups[name].get("selectedCandidatePairId"))
                                  if isinstance(pair, str) and pair in groups))
    ice = []
    for pair in selected:
        group = groups[pair]
        ends = [groups.get(last(group, f"{side}CandidateId"), {}) for side in ("local", "remote")]
        ice.append({
            "candidates": [{"type": safe_choice(last(end, "candidateType"), ("host", "srflx", "prflx", "relay")),
                            "protocol": safe_choice(last(end, "protocol"), ("udp", "tcp")),
                            "relayProtocol": safe_choice(last(end, "relayProtocol"), ("udp", "tcp", "tls"))}
                           for end in ends],
            "rttMs": gauge(group.get("currentRoundTripTime"), 1000),
        })
    inbound = []
    for name in by_type["inbound-rtp"]:
        group = groups[name]
        kind = safe_choice(last(group, "kind") or last(group, "mediaType"), ("audio", "video"))
        codec = groups.get(last(group, "codecId"), {})
        mime = str(last(codec, "mimeType") or "").lower().partition("/")[2]
        counters = {field: rate_summary(group.get(field), signed=field == "packetsLost") for field in COUNTERS}
        decoder = last(group, "decoderImplementation")
        decoder = next((known for known in ("VideoToolbox", "D3D11", "Vaapi", "FFmpeg", "ExternalDecoder",
                                            "libvpx", "dav1d", "MojoVideoDecoder")
                        if isinstance(decoder, str) and known.lower() in decoder.lower()), None)
        inbound.append({
            "kind": kind, "codec": mime if mime in CODECS else None,
            "parameters": fmtp(str(last(codec, "sdpFmtpLine") or "")),
            "decoder": decoder, "powerEfficientDecoder": last(group, "powerEfficientDecoder")
            if type(last(group, "powerEfficientDecoder")) is bool else None,
            "bitrateMbps": round(counters["bytesReceived"]["perSecond"] * 8 / 1e6, 4)
            if counters["bytesReceived"] else None,
            "gauges": {field: gauge(group.get(field), 1000 if field == "jitter" else 1) for field in GAUGES},
            "counters": counters,
            "repair": {label: ("observed" if counters[field]["delta"] > 0 else "zero_observed")
                       if counters[field] else "unavailable"
                       for label, field in (("FEC", "fecPacketsReceived"), ("RTX", "retransmittedPacketsReceived"))},
            "delayMs": {field: unit_delay(group.get(field), group.get(denominator))
                        for field, denominator in (("jitterBufferDelay", "jitterBufferEmittedCount"),
                        ("jitterBufferTargetDelay", "jitterBufferEmittedCount"),
                        ("jitterBufferMinimumDelay", "jitterBufferEmittedCount"), ("totalDecodeTime", "framesDecoded"))},
        })
    sdp = descriptions(peer)
    answer = sdp.get("setLocalDescription-answer") or sdp.get("setRemoteDescription-answer", [])
    negotiated = [{"kind": section["kind"], **section["repairAdvertised"],
                   "opusInbandFec": any(codec.get("name") == "opus" and
                       codec.get("parameters", {}).get("useinbandfec") == "1"
                       for codec in section["codecs"].values())}
                  for section in answer if section["active"]]
    return {"sdp": sdp, "repairInAnswer": negotiated, "selectedIcePairs": ice, "inbound": inbound}


def analyze(path):
    with path.open("rb") as header:
        compressed = header.read(2) == b"\x1f\x8b"
    with (gzip.open if compressed else open)(path, "rt", encoding="utf-8-sig") as source:
        data = json.load(source)
    peers = data.get("PeerConnections")
    if not isinstance(peers, dict):
        raise ValueError("Expected standard WebRTC-Internals JSON, not the alternative RTCStats dump")
    return [analyze_peer(peer) for peer in peers.values()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geforce", type=Path)
    parser.add_argument("cloudgaming", type=Path)
    args = parser.parse_args()
    try:
        result = {"geforceNow": analyze(args.geforce), "cloudgaming": analyze(args.cloudgaming)}
    except (ValueError, TypeError, KeyError, OSError):
        parser.error("Input unreadable or unsupported; use standard Chrome WebRTC-Internals JSON or JSON.gz")
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
