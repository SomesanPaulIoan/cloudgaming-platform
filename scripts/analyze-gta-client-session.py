"""Summarize one real browser export and join it to isolated native frame logs."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from statistics import mean

from importlib import import_module
base = import_module("analyze-client-stream-export")


def stamp(value):
    return datetime.fromisoformat(value).timestamp()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("browser", type=Path)
    p.add_argument("native", type=Path)
    p.add_argument("--previous", type=Path)
    a = p.parse_args()
    samples = json.loads(a.browser.read_text())["samples"]
    times = [stamp(row["at"]) for row in samples]
    if any(x >= y for x, y in zip(times, times[1:])):
        p.error("Export timestamps must be strictly increasing")
    elapsed = times[-1] - times[0]
    groups = {}
    for line in a.native.open():
        row = json.loads(line)
        if not row["frames"]:
            continue
        group = groups.setdefault(row["log"], (stamp(row["birthTime"]), {}))
        group[1].update(row["frames"])
    _, (birth, frames) = max(groups.items(), key=lambda pair: len(pair[1][1]))
    anchor = birth - min(frames) / 1e9
    native = [(anchor + ns / 1e9, ms) for ns, ms in sorted(frames.items())]
    overlap = [ms for at, ms in native if times[0] <= at <= times[-1]]
    def low(rate):
        tail = sorted(overlap, reverse=True)[:max(1, round(len(overlap)*rate))]
        return round(1000/mean(tail), 2)
    overlaps = [(at, ms) for at, ms in native if times[0] <= at <= times[-1]]
    stats = base.summarize(samples)
    stats.update(durationSeconds=round(elapsed, 3),
                 rttAtLeast100=sum((s.get("rttMs") or 0) >= 100 for s in samples),
                 drops=sum(s.get("dropped") or 0 for s in samples),
                 callbacksSkipped=sum(s.get("missedCallbacks") or 0 for s in samples))
    marks = [times[0]] + [at for at,s in zip(times,samples) if s.get("freezes")] + [times[-1]]
    stats["maximumWithoutReportedFreezeSeconds"] = round(max(y-x for x,y in zip(marks,marks[1:])),3)
    selected = ("at","rttMs","jitterMs","freezes","freezeMs","encodedFps","streamFps","captureToSendMs",
                "encodingMs","decodingMs","nackDelta","pliDelta","netLostDelta","dropped")
    events = []
    timeline = [x for s in samples for x in s.get("rtpFrameTimeline",[]) if len(x)>4 and x[4] is not None]
    for index, (at, sample) in enumerate(zip(times, samples)):
        if not sample.get("freezes") and not 0 < (sample.get("encodedFps") or 100) <= 12:
            continue
        window = [ms for ts, ms in native if times[max(0,index-1)]-.25 <= ts <= at+.25]
        records = sample.get("rtpFrameTimeline", [])
        if records:
            left, right = records[0][4], records[-1][4]
            pairs = []
            for x,y in zip(timeline,timeline[1:]):
                if left-1600 <= y[4] <= right+40 and x[1] is not None and y[1] is not None:
                    pairs.append((round(y[4]-x[4],2),round(y[1]-x[1],2),round(((y[0]-x[0]) % 2**32)/90,2)))
        else:
            pairs = []
        events.append({**{k:sample.get(k) for k in selected},
                       "nativeFramesNearby":len(window),"nativeMaxMs":max(window,default=None),
                       "largestGapsPresentationReceiveRtpMs":sorted(pairs,reverse=True)[:2]})
    output = {"browser":stats, "native": {"frames":len(overlap),
              "meanFps":round((len(overlaps)-1)/(overlaps[-1][0]-overlaps[0][0]),2),
              "onePercentLowFps":low(.01),"pointOnePercentLowFps":low(.001),
              "frametimeMs":base.distribution(overlap),
              "p99.9Ms":sorted(overlap)[round((len(overlap)-1)*.999)],
              "timeAnchor":"Approximate guest file birth time minus first logged elapsed frame time"},
              "events":events}
    if a.previous:
        before=json.loads(a.previous.read_text())["samples"]
        left=max((i for i,(x,y) in enumerate(zip(before,before[1:]),1) if stamp(y["at"])-stamp(x["at"])>3),default=-1)+1
        prev=before[left:]
        duration=stamp(prev[-1]["at"])-stamp(prev[0]["at"])
        count=sum(s.get("freezes") or 0 for s in prev)
        output["previous"]={"seconds":round(duration,3),"freezes":count,
                            "freezeRateReductionPercent":round(100*(1-(stats["freezes"]/elapsed)/(count/duration)),2)}
    print(json.dumps(output,indent=2))


if __name__=="__main__":
    main()
