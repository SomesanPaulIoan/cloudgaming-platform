"""Measure scoped ICE binding timings at either side of the QA path."""
import hashlib
from ipaddress import IPv4Address
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
from uuid import UUID


session, seconds = str(UUID(sys.argv[1])), int(sys.argv[2])
if not 60 <= seconds <= 650:
    raise SystemExit("Invalid QA capture duration")
role = sys.argv[3] if len(sys.argv) > 3 else "rig"
rig = sys.argv[7] if len(sys.argv) >= 8 else "rig4"
packet_headers = sys.argv[8:9] == ["packet-headers"]
target_ip, source_ip, uplink, port = {
    "rig2": ("86.125.131.3", "86.124.100.90", "eno1", 51000),
    "rig3": ("86.125.131.3", "86.124.100.90", "eno2", 52000),
    "rig4": ("86.124.100.90", "86.125.131.3", "eno2", 53000),
}[rig]
if packet_headers and len(sys.argv) == 10:
    scoped_ip = IPv4Address(sys.argv[9])
    if not scoped_ip.is_global or str(scoped_ip) == target_ip:
        raise SystemExit("Expected a distinct public QA client IPv4")
    source_ip = str(scoped_ip)
namespace = f"pcg-staging-{session}"
prefix = []
if role in ("rig", "source"):
    if not Path(f"/run/netns/{namespace}").exists():
        raise SystemExit("Expected an owned QA namespace")
    peer_ip, nic, metric = source_ip, uplink, "rigResidenceMs"
    if role == "source":
        interfaces = json.loads(subprocess.check_output(("ip", "-n", namespace, "-j", "link", "show"), timeout=3))
        taps = [row["ifname"] for row in interfaces if row["ifname"].startswith("pe")]
        if len(taps) != 1:
            raise SystemExit("Expected one owned QA egress TAP")
        nic = taps[0]
        prefix = ["ip", "netns", "exec", namespace]
elif role == "browser":
    peer_ip = target_ip
    route = json.loads(subprocess.check_output(("ip", "-j", "route", "get", peer_ip), timeout=3))
    nic, metric = route[0]["dev"], "browserWireRttMs"
else:
    raise SystemExit("Unexpected QA capture role")
peer = socket.inet_aton(peer_ip)
kind = sys.argv[4] if len(sys.argv) > 4 else "ice"
rtp = kind == "rtp"
timing_id = int(sys.argv[5]) if len(sys.argv) >= 6 and rtp else 0
send_time_id = int(sys.argv[6]) if len(sys.argv) >= 7 and rtp else 0
if kind not in ("ice", "rtp") or not all(0 <= v <= 255 for v in (timing_id, send_time_id)) or len(sys.argv) > 10 or (len(sys.argv) > 8 and not (packet_headers and rtp)):
    raise SystemExit("Invalid QA capture arguments")
if role == "source" and not rtp:
    raise SystemExit("TAP captures are reserved for RTP comparisons")


def timing_extensions(data, rtp_start, timing_id, send_time_id):
    if not (timing_id or send_time_id) or not data[rtp_start] & 0x10:
        return {}
    offset = rtp_start + 12 + 4 * (data[rtp_start] & 0x0f)
    if len(data) < offset + 4:
        return {}
    profile, words = struct.unpack_from("!HH", data, offset)
    index = offset + 4
    end = min(index + words * 4, len(data))
    result = {}
    while index < end:
        header = data[index]
        index += 1
        if header == 0:
            continue
        if profile == 0xbede:
            identifier, size = header >> 4, (header & 15) + 1
            if identifier == 15:
                break
        elif profile & 0xfff0 == 0x1000 and index < end:
            identifier, size = header, data[index]
            index += 1
        else:
            break
        if index + size > end:
            break
        if identifier == timing_id and size == 13 and data[index] == 1:
            start, finish, packed = struct.unpack_from("!HHH", data, index + 1)
            if start <= finish <= packed:
                result["videoTimingMs"] = start, finish, packed
        elif identifier == send_time_id and size == 3:
            result["absSendTime24"] = int.from_bytes(data[index:index+3], "big")
        index += size
    return result


packet_filter = (
    f"ip and host {peer_ip} and udp port {port} and udp[12:4] = 0x2112a442 "
    "and (udp[8:2] = 0x0001 or udp[8:2] = 0x0101)"
)
if rtp:
    direction = "src" if role == "browser" else "dst"
    packet_filter = (f"ip and {direction} host {peer_ip} and udp src port {port} "
                     "and (udp[8] & 192 = 128) and (udp[9] & 127 >= 96)")
command = ["timeout", str(seconds), *prefix, "tcpdump", "-n", "-p", "-i", nic, "-U",
           "-s", "54" if packet_headers else "182" if timing_id or send_time_id else "54" if rtp else "70", "-w", "-", packet_filter]
with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
    pipe = process.stdout
    global_header = pipe.read(24)
    if len(global_header) != 24:
        raise SystemExit("QA packet header capture could not start")
    precision = {
        b"\xd4\xc3\xb2\xa1": ("<", 1_000_000),
        b"\xa1\xb2\xc3\xd4": (">", 1_000_000),
        b"\x4d\x3c\xb2\xa1": ("<", 1_000_000_000),
        b"\xa1\xb2\x3c\x4d": (">", 1_000_000_000),
    }
    order, divisor = precision[global_header[:4]]
    if struct.unpack_from(order + "I", global_header, 20)[0] != 1:
        raise SystemExit("Unexpected capture link type")
    pending = {}
    frames = {}
    streams = {}
    while header := pipe.read(16):
        if len(header) != 16:
            break
        sec, tick, length, _ = struct.unpack(order + "IIII", header)
        data = pipe.read(length)
        offset = 14
        if data[12:14] in (b"\x81\x00", b"\x88\xa8"):
            offset += 4
        if len(data) < offset + (40 if rtp else 48) or data[offset - 2:offset] != b"\x08\x00":
            continue
        udp = offset + (data[offset] & 15) * 4
        if len(data) < udp + (20 if rtp else 28):
            continue
        src, dst = data[offset + 12:offset + 16], data[offset + 16:offset + 20]
        source, target = struct.unpack_from("!HH", data, udp)
        at = sec + tick / divisor
        if rtp:
            sequence, timestamp, ssrc = struct.unpack_from("!HII", data, udp + 10)
            if packet_headers:
                print(json.dumps({"at": at, "rtpId": timestamp, "sequence": sequence, "ssrc": ssrc,
                                  "marker": bool(data[udp + 9] & 128),
                                  "payloadType": data[udp + 9] & 127}), flush=True)
                continue
            highest, reordered, gaps = streams.get(ssrc, (sequence, 0, 0))
            advance = ((sequence - highest + 32768) & 65535) - 32768
            if advance > 0:
                highest = sequence
                gaps += advance - 1
            elif advance < 0:
                reordered += 1
            streams[ssrc] = highest, reordered, gaps
            key = (ssrc, timestamp)
            first, count = frames.pop(key, (at, 0))
            if data[udp + 9] & 128:
                print(json.dumps({"at": at, "firstAt": first, "packets": count + 1,
                                  "rtpId": timestamp, "sequence": sequence, "ssrc": ssrc,
                                  "outOfOrderPackets": reordered, "forwardSequenceHoles": gaps,
                                  **timing_extensions(data, udp + 8, timing_id, send_time_id)}), flush=True)
            else:
                frames[key] = first, count + 1
                if len(frames) > 256:
                    del frames[next(iter(frames))]
            continue
        stun = data[udp + 8:udp + 28]
        from_client = src == peer if role == "rig" else dst == peer
        from_rig = dst == peer if role == "rig" else src == peer
        key = stun[8:], source if from_client else target
        if stun[:2] == b"\x00\x01" and from_client and target == port:
            pending.setdefault(key, at)
            if len(pending) > 512:
                del pending[next(iter(pending))]
        elif stun[:2] == b"\x01\x01" and from_rig and source == port:
            arrived = pending.pop(key, None)
            if arrived is not None and arrived <= at:
                pair = hashlib.blake2s(key[0], digest_size=8, person=b"pcg-ice4").hexdigest()
                print(json.dumps({"at": at, "pair": pair, metric: round((at - arrived) * 1000, 3)}),
                      flush=True)
