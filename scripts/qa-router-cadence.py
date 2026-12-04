"""Bounded frame-train test for authorized endpoints. No network configuration changes."""
import argparse
from collections import Counter
import json
from ipaddress import ip_address
import secrets
import socket
import struct
import time

HEADER = struct.Struct("!16sIHHH")
RATES = (4, 10, 15)
SECONDS = 10
FPS = 60
SIZES = (1250, 1243, 1243, 1243, 1171, 1171, 1044, 946, 1243, 208)


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[round((len(ordered) - 1) * fraction)], 3)


def kernel_stamp(ancillary):
    for level, kind, value in ancillary:
        if level == socket.SOL_SOCKET and kind == getattr(socket, "SO_TIMESTAMPNS", 35):
            sec, ns = struct.unpack("@ll", value)
            return sec * 10**9 + ns
    raise RuntimeError("Kernel RX timestamp unavailable")


def packets_per_frame(rate):
    return round(rate * 1e6 / (8 * FPS * (sum(SIZES) / len(SIZES))))


def send(token, peers, port):
    family = socket.AF_INET6 if ip_address(peers[0]).version == 6 else socket.AF_INET
    if any(ip_address(peer).version != ip_address(peers[0]).version for peer in peers):
        raise ValueError("Use one address family per sender")
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.bind(("::" if family == socket.AF_INET6 else "0.0.0.0", 0))
        sock.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_TIMESTAMPNS", 35), 1)
        sock.setblocking(False)
        allowed = {(peer, port) for peer in peers}
        stamps, rtt = {}, {phase: {peer: [] for peer, _ in allowed} for phase in range(len(RATES))}
        sequence = 0
        for phase, rate in enumerate(RATES):
            start = time.monotonic() + .1
            packets = packets_per_frame(rate)
            for frame in range(FPS * SECONDS):
                target = start + frame / FPS
                time.sleep(max(0, target - time.monotonic()))
                for index in range(packets):
                    size = SIZES[index % len(SIZES)]
                    data = HEADER.pack(token, sequence, frame, index, phase) + bytes(size - HEADER.size)
                    if index == 0 and frame % 6 == 0:
                        stamps[sequence] = (phase, time.time_ns())
                    for destination in sorted(allowed):
                        sock.sendto(data, destination)
                    sequence += 1
                while True:
                    try:
                        data, ancillary, _, address = sock.recvmsg(HEADER.size, socket.CMSG_SPACE(16))
                    except BlockingIOError:
                        break
                    if address[:2] in allowed and len(data) == HEADER.size:
                        key, seq, *_ = HEADER.unpack(data)
                        if secrets.compare_digest(token, key) and seq in stamps:
                            sent_phase, sent_at = stamps[seq]
                            rtt[sent_phase][address[0]].append((kernel_stamp(ancillary) - sent_at) / 1e6)
            print(json.dumps({"phase": phase, "rate_approx_mbps_per_receiver": rate,
                              "frames": FPS * SECONDS, "packets_per_frame": packets,
                              "application_echo_rtt_p95_ms": {peer: percentile(xs, .95)
                                                              for peer, xs in rtt[phase].items()}}), flush=True)


def receive(token, expected, port, bind, trace):
    phases = {phase: {} for phase in range(len(RATES))}
    timestamp_ns = getattr(socket, "SO_TIMESTAMPNS", 35)
    family = socket.AF_INET6 if ip_address(bind).version == 6 else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, timestamp_ns, 1)
        sock.bind((bind, port))
        sock.settimeout(.5)
        print("ready", flush=True)
        deadline = time.monotonic() + 60
        order = Counter()
        highest = -1
        while time.monotonic() < deadline:
            try:
                data, ancillary, _, address = sock.recvmsg(1300, socket.CMSG_SPACE(16))
            except TimeoutError:
                continue
            if address[0] != expected or len(data) < HEADER.size:
                continue
            key, seq, frame, index, phase = HEADER.unpack_from(data)
            if not secrets.compare_digest(key, token) or phase not in phases or frame >= FPS * SECONDS:
                continue
            stamp = kernel_stamp(ancillary)
            if not any(phases.values()):
                deadline = time.monotonic() + len(RATES) * (SECONDS + .1) + 2
            if seq in phases[phase]:
                continue
            order[phase] += seq < highest
            highest = max(highest, seq)
            phases[phase][seq] = (frame, stamp)
            if index == 0 and frame % 6 == 0:
                sock.sendto(data[:HEADER.size], address)
    for phase, observed in phases.items():
        if trace:
            print(json.dumps({"trace": phase, "packets": observed}), flush=True)
        expected_packets = packets_per_frame(RATES[phase])
        counts = Counter(frame for frame, _ in observed.values())
        frames = {}
        for frame, stamp in observed.values():
            if counts[frame] == expected_packets:
                frames[frame] = max(stamp, frames.get(frame, 0))
        gaps = [(frames[b] - frames[a]) / 1e6 for a, b in zip(sorted(frames), sorted(frames)[1:])]
        jitter = [abs(gap - 1000 / FPS) for gap in gaps]
        print(json.dumps({"phase": phase, "packets": len(observed), "complete_frames": len(frames),
                          "missing_packets": FPS * SECONDS * expected_packets - len(observed),
                          "sequence_first": min(observed, default=None), "sequence_last": max(observed, default=None),
                          "reordered": order[phase], "completion_gap_p95_ms": percentile(gaps, .95),
                          "completion_gap_p99_ms": percentile(gaps, .99),
                          "cadence_jitter_p95_ms": percentile(jitter, .95),
                          "gaps_over_50_ms": sum(gap > 50 for gap in gaps)}), flush=True)


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("mode", choices=("send", "receive"))
parser.add_argument("token", type=bytes.fromhex)
parser.add_argument("port", type=int)
parser.add_argument("peers", nargs="+")
parser.add_argument("--bind", default="0.0.0.0")
parser.add_argument("--trace", action="store_true")
parser.add_argument("--single", action="store_true", help="one 15 Mbps step")
args = parser.parse_args()
args.peers = [str(ip_address(peer)) for peer in args.peers]
if args.single:
    RATES = (15,)
if len(args.token) != 16 or not 40000 < args.port < 49000 or not 1 <= len(args.peers) <= 3:
    parser.error("Invalid probe bounds")
if args.mode == "receive":
    if len(args.peers) != 1:
        parser.error("One authorized sender required")
    receive(args.token, args.peers[0], args.port, args.bind, args.trace)
else:
    send(args.token, args.peers, args.port)
