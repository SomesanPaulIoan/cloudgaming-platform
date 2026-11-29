#!/usr/bin/env python3
"""Count playout-delay values in hex UDP payloads from a scoped SRTP capture."""

import argparse
from collections import Counter
import json
import sys


def playout_delay(packet, ext_id):
    offset = 12 + 4 * (packet[0] & 15)
    if not packet[0] & 16:
        return None
    if len(packet) < offset + 4:
        raise ValueError("truncated RTP extension header")
    if packet[offset:offset + 2] != b'\xbe\xde':
        return None
    size = int.from_bytes(packet[offset + 2:offset + 4], "big") * 4
    extensions = packet[offset + 4:offset + 4 + size]
    if len(extensions) != size:
        raise ValueError("truncated RTP extension block")
    index = 0
    while index < len(extensions):
        header = extensions[index]
        index += 1
        if header == 0:
            continue
        identifier, length = header >> 4, (header & 15) + 1
        if identifier == 15:
            break
        value = extensions[index:index + length]
        if len(value) != length:
            raise ValueError("truncated RTP extension element")
        if identifier == ext_id:
            if length != 3:
                raise ValueError("playout-delay requires three bytes")
            limits = int.from_bytes(value, "big")
            return (limits >> 12) * 10, (limits & 4095) * 10
        index += length
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", type=int, required=True, choices=range(1, 15))
    parser.add_argument("--pt", type=int, default=97, choices=range(128))
    parser.add_argument("--expect-ms", type=int, nargs=2, metavar=("MIN", "MAX"))
    args = parser.parse_args()
    values = Counter()
    packets = invalid = 0
    for line in sys.stdin:
        packet = bytes.fromhex(line.replace(":", ""))
        if len(packet) < 12 or packet[0] >> 6 != 2 or packet[1] & 127 != args.pt:
            continue
        packets += 1
        try:
            value = playout_delay(packet, args.id)
        except ValueError:
            invalid += 1
            continue
        if value is not None:
            values[value] += 1
    print(json.dumps({
        "payloadType": args.pt,
        "packets": packets,
        "malformed": invalid,
        "missing": packets - invalid - sum(values.values()),
        "playoutDelayMs": {f"{low}-{high}": count for (low, high), count in sorted(values.items())},
    }))
    if args.expect_ms is not None:
        expected = values.get(tuple(args.expect_ms), 0)
        return int(not expected or expected != packets)
    return int(packets == 0 or invalid > 0)


if __name__ == "__main__":
    sys.exit(main())
