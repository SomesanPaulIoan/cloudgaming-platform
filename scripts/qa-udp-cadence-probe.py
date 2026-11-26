"""Short synthetic UDP cadence probe. No game, browser or production packets."""
import argparse
import secrets
import socket
import struct
import sys
import time
from collections import defaultdict
from ipaddress import IPv4Address


HEADER = struct.Struct("!16sIHHQ")
PAYLOAD = 1200
PACKETS = 26
HZ = 60


def summarize(stream, expected):
    print("phase,sent_frames,complete,incomplete,unseen,send_p99_ms,kernel_p99_ms,"
          "userspace_p99_ms,kernel_gaps_above_50,userspace_gaps_above_50,"
          "receiver_dispatch_p99_ms,reordered_packets,receive_burst_p99_ms")
    for phase, frames in enumerate(stream):
        complete = sorted((i, rows) for i, rows in frames.items() if len(rows) == PACKETS)
        tx, kernel, user, dispatch, bursts = [], [], [], [], []
        reordering = 0
        for _, rows in complete:
            wires = [r[1] for r in rows.values()]
            bursts.append((max(wires)-min(wires))/1e6)
            dispatch.extend((r[2]-r[1])/1e6 for r in rows.values())
            highest = -1
            for sequence in rows:
                reordering += sequence < highest
                highest = max(highest, sequence)
        for (previous_id, previous), (current_id, current) in zip(complete, complete[1:]):
            if current_id != previous_id + 1:
                continue
            for index, output in enumerate((tx, kernel, user)):
                output.append((max(r[index] for r in current.values()) -
                               max(r[index] for r in previous.values())) / 1e6)
        def p99(xs):
            return round(sorted(xs)[int((len(xs)-1)*.99)], 3) if xs else None
        print(phase, expected, len(complete), len(frames)-len(complete), expected-len(frames),
              p99(tx), p99(kernel), p99(user), sum(gap > 50 for gap in kernel),
              sum(gap > 50 for gap in user), p99(dispatch), reordering, p99(bursts), sep=",")


def receive(args):
    stream = [defaultdict(dict), defaultdict(dict)]
    if sys.platform != "linux" or struct.calcsize("@ll") != 16:
        raise RuntimeError("Kernel timestamps require a 64-bit Linux receiver")
    # Linux SO_TIMESTAMPNS_OLD uses native struct timespec on this ABI.
    timestamp_ns = getattr(socket, "SO_TIMESTAMPNS", 35)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, timestamp_ns, 1)
        sock.bind(("0.0.0.0", 0))
        sock.settimeout(1)
        print(sock.getsockname()[1], flush=True)
        deadline = time.monotonic() + args.seconds * 2 + 30
        while time.monotonic() < deadline:
            try:
                packet, ancillary, _, (ip, _) = sock.recvmsg(PAYLOAD + 1, socket.CMSG_SPACE(16))
            except TimeoutError:
                continue
            arrived = time.time_ns()
            if ip != args.peer or len(packet) != PAYLOAD:
                continue
            token, frame, number, phase, sent = HEADER.unpack_from(packet)
            if not secrets.compare_digest(token, args.token) or phase > 1 or number >= PACKETS:
                continue
            if frame >= args.seconds * HZ:
                continue
            stamp = next((struct.unpack("@ll", data) for level, kind, data in ancillary
                          if level == socket.SOL_SOCKET and kind == timestamp_ns), None)
            if stamp is None:
                raise RuntimeError("Kernel packet timestamp missing")
            received = stamp[0]*1_000_000_000 + stamp[1]
            stream[phase][frame].setdefault(number, (sent, received, arrived))
    summarize(stream, args.seconds * HZ)


def send(args):
    interval = 1_000_000_000 // HZ
    body = bytes(PAYLOAD - HEADER.size)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((args.peer, args.port))
        for phase in ((1, 0) if args.paced_first else (0, 1)):
            timeline = time.monotonic_ns() + interval
            for frame in range(args.seconds * HZ):
                for number in range(PACKETS):
                    target = timeline + frame * interval + phase * number * 400_000
                    pending = target - time.monotonic_ns()
                    if pending > 0:
                        time.sleep(pending / 1e9)
                    header = HEADER.pack(args.token, frame, number, phase, time.monotonic_ns())
                    sock.send(header + body)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("send", "receive"))
    p.add_argument("peer", type=lambda ip: str(IPv4Address(ip)))
    p.add_argument("token", type=bytes.fromhex)
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("--port", type=int)
    p.add_argument("--paced-first", action="store_true")
    args = p.parse_args()
    if len(args.token) != 16 or not 10 <= args.seconds <= 90 or (
        args.mode == "send" and not 1024 <= (args.port or 0) <= 65535
    ):
        p.error("Invalid probe bounds")
    (send if args.mode == "send" else receive)(args)


if __name__ == "__main__":
    main()
