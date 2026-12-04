"""Correlate video ingress gaps with independent CPU deadline pauses on the browser host."""
import argparse
import csv
import json
from pathlib import Path


def clocks(path):
    with path.open() as data:
        for row in csv.DictReader(data):
            start, end = int(row["deadline_ns"]), int(row["actual_ns"])
            if end - start >= 80_000_000:
                yield start, end


def markers(path, ssrc):
    with path.open() as data:
        for line in data:
            row = json.loads(line)
            if row.get("ssrc") == ssrc:
                yield (row["rtpId"], row["sequence"]), row["at"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("anchor", "clock_a", "clock_b", "egress", "ingress"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("video_ssrc", type=int)
    args = parser.parse_args()
    anchor = json.loads(args.anchor.read_text())
    offset = anchor["epochNs"] - anchor["monotonicNs"]
    other_clock = list(clocks(args.clock_b))
    common = [(max(a, c), min(b, d)) for a, b in clocks(args.clock_a)
              for c, d in other_clock if min(b, d) - max(a, c) >= 60_000_000]
    ingress = dict(markers(args.ingress, args.video_ssrc))
    links = [(tx, ingress[key]) for key, tx in markers(args.egress, args.video_ssrc) if key in ingress]
    cases = []
    for (tx_a, rx_a), (tx_b, rx_b) in zip(links, links[1:]):
        tx_gap, rx_gap = tx_b - tx_a, rx_b - rx_a
        if not 0 < tx_gap < 0.05 or rx_gap < 0.1:
            continue
        rx_start, rx_end = round(rx_a * 1e9) - offset, round(rx_b * 1e9) - offset
        overlap = max((min(end, rx_end) - max(start, rx_start) for start, end in common), default=0)
        cases.append({"ingressEndEpoch": rx_b, "egressGapMs": round(tx_gap*1000, 3),
                      "ingressGapMs": round(rx_gap*1000, 3),
                      "commonClockOverlapMs": round(max(0, overlap)/1e6, 3)})
    print(json.dumps({"pairedFrames": len(links), "commonDeadlinePauses": len(common), "ingressGaps": cases}))


if __name__ == "__main__":
    main()
