"""Compare cumulative CloudGaming browser exports without exposing their contents."""
import argparse
from collections import Counter
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import median, quantiles


FIELDS = ("streamFps", "encodedFps", "gameFps", "rttMs", "iceFreshRttMs", "encodingMs", "decodingMs",
          "bitrateMbps", "jitterMs", "bufferMs", "bufferTargetMs", "effectiveBufferTargetMs",
          "minimumBufferMs", "statsReadMs", "missedCallbacks")
SERIES = ("presentationGapsMs", "decodeSamplesMs", "submitToDisplaySamplesMs", "callbackDeliverySamplesMs")


def distribution(values):
    numeric = [v for v in values if type(v) in (int, float) and math.isfinite(v)]
    if not numeric:
        return None
    ranks = quantiles(numeric, n=100, method="inclusive") if len(numeric) > 1 else numeric * 99
    return dict(p5=round(ranks[4], 3), p50=round(median(numeric), 3), p95=round(ranks[94], 3),
                p99=round(ranks[98], 3), maximum=round(max(numeric), 3))


def summarize(samples):
    output = {key: distribution(row.get(key) for row in samples) for key in FIELDS}
    output.update({key: distribution(v for row in samples for v in (row.get(key) or ())) for key in SERIES})
    output.update(samples=len(samples), freezes=sum(row.get("freezes") or 0 for row in samples),
                  freezeMs=round(sum(row.get("freezeMs") or 0 for row in samples), 3),
                  lowRttFreezes=sum(row.get("freezes") or 0 for row in samples
                                    if isinstance(row.get("rttMs"), (float, int)) and row["rttMs"] <= 30),
                  bitrateRequests=Counter(str(row.get("sentBitrateTarget")) for row in samples))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("older", type=Path)
    parser.add_argument("newer", type=Path)
    args = parser.parse_args()
    old, new = [json.loads(path.read_text())["samples"] for path in (args.older, args.newer)]
    if not new or old != new[:len(old)]:
        parser.error("The earlier samples are not an identical prefix")
    times = [datetime.fromisoformat(row["at"]) for row in new]
    if any(b <= a for a, b in zip(times, times[1:])):
        parser.error("The export contains duplicate or unordered timestamps")
    gaps = [(i, (b-a).total_seconds()) for i, (a, b) in enumerate(zip(times, times[1:]), start=1)
            if (b-a).total_seconds() > 3]
    continuous = new[gaps[-1][0]+1:] if gaps else new
    print(json.dumps({"duplicatePrefix": len(old), "collectionGaps": gaps,
                      "all": summarize(new), "finalContinuous": summarize(continuous)}, indent=2))


if __name__ == "__main__":
    main()
