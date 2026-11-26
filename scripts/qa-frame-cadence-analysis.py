"""Calculate game and browser frame cadence in aligned windows."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from math import ceil, floor
from pathlib import Path
from statistics import StatisticsError, correlation, median


def timestamp(value):
    return datetime.fromisoformat(value).timestamp()


THRESHOLDS_MS = (25, 33, 50, 75, 100)


def summary(values):
    if not values:
        return None
    ordered = sorted(values)
    return {"n":len(values),"p50":round(median(values),3),"p95":round(ordered[ceil(.95*len(values))-1],3),
            "p99":round(ordered[ceil(.99*len(values))-1],3),
            "p99.9":round(ordered[ceil(.999*len(values))-1],3),"max":round(ordered[-1],3),
            "aboveMs":{str(ms):sum(x>ms for x in values) for ms in THRESHOLDS_MS},
            "atLeast33Ms":sum(x>=33.333 for x in values),"atLeast50Ms":sum(x>=50 for x in values),
            "atLeast100Ms":sum(x>=100 for x in values)}


def autocorrelation(values, lag):
    pairs = [(a,b) for a,b in zip(values,values[lag:]) if a is not None and b is not None]
    if len(pairs) < 20:
        return None
    try:
        return round(correlation(*zip(*pairs)),3)
    except StatisticsError:
        return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("browser", type=Path)
    p.add_argument("native", type=Path, help="MangoHud JSONL or - for browser-only runs")
    p.add_argument("windows", type=Path)
    a = p.parse_args()
    doc=json.loads(a.browser.read_text())
    rows=doc["samples"]
    first,last=timestamp(rows[0]["at"]),timestamp(rows[-1]["at"])
    lines=[] if a.native == Path("-") else [json.loads(line) for line in a.native.open()]
    groups=defaultdict(dict)
    for line in lines:
        groups[line["log"]].update(line["frames"])
    native=[]
    if groups:
        log,frames=max(groups.items(),key=lambda pair:len(pair[1]))
        birth=timestamp(next(line["birthTime"] for line in lines if line["log"]==log))
        first_frame=min(frames)
        native=[(birth+(ns-first_frame)/1e9, ms) for ns,ms in sorted(frames.items())]
    records=[(row,x) for row in rows for x in row.get("rtpFrameTimeline",[]) if len(x)==6 and x[4] is not None]
    approximate_origin=median(timestamp(row["at"])*1000-row["rtpFrameTimeline"][-1][4]
                              for row in rows if row.get("rtpFrameTimeline") and row["rtpFrameTimeline"][-1][4] is not None) if records else first*1000
    observed=[]
    omitted=[]
    stalled_stages=Counter()
    nonpositive_display=0
    for (previous,x),(row,y) in zip(records,records[1:]):
        if previous.get("frameClockOriginMs") != row.get("frameClockOriginMs"):
            continue
        if x[5] is None or y[5] is None:
            continue
        step=y[5]-x[5]
        at=(row.get("frameClockOriginMs") or approximate_origin)/1000+y[4]/1000
        if step>1:
            omitted.append((at,step-1))
        elif step == 1 and y[4] <= x[4]:
            nonpositive_display += 1
        elif step == 1:
            rtp=((y[0]-x[0])%2**32)/90
            arrival=y[1]-x[1] if x[1] is not None and y[1] is not None else None
            if 0<rtp<2000:
                display = y[4] - x[4]
                submitted = y[3] - x[3] if x[3] is not None and y[3] is not None else None
                observed.append((at,display,rtp,arrival,y[2]))
                if display >= 50:
                    if rtp >= 50:
                        stage = "mediaTimestamp"
                    elif arrival is None or arrival < 0:
                        stage = "unknownReceiveOrReorder"
                    elif arrival >= 50:
                        stage = "completeFrameArrival"
                    elif submitted is None or submitted < 0:
                        stage = "unknownSubmit"
                    elif submitted >= 50:
                        stage = "receiveToCompositorSubmission"
                    else:
                        stage = "afterCompositorSubmission"
                    stalled_stages[stage] += 1
    result={}
    with a.windows.open("w") as out:
        for seconds in (1,5,10):
            buckets=defaultdict(lambda:defaultdict(list))
            def add(at,key,value):
                index=floor((at-first)/seconds)
                if 0<=index<floor((last-first)/seconds) and value is not None:
                    buckets[index][key].append(value)
            for at,ms in native:
                add(at,"game",ms)
            for at,ms,rtp,arrival,decode in observed:
                add(at,"presentation",ms)
                add(at,"rtp",rtp)
                if arrival is not None and arrival>=0:
                    add(at,"arrival",arrival)
                add(at,"decode",decode)
            for at,value in omitted:
                add(at,"omitted",value)
            for row in rows:
                at=timestamp(row["at"])
                for key in ("rttMs","iceFreshRttMs","jitterMs","freezes"):
                    add(at,key,row.get(key))
            stats=[]
            for index in range(floor((last-first)/seconds)):
                data=buckets[index]
                w={key:summary(values) for key,values in data.items() if key not in ("omitted","freezes")}
                w.update(seconds=seconds,startOffset=index*seconds, missedCallbacks=sum(data["omitted"]),freezes=sum(data["freezes"]))
                out.write(json.dumps(w)+"\n")
                stats.append(w)
            enough=[w for w in stats if w.get("presentation") and w["presentation"]["n"]>=8*seconds]
            active=[w for w in enough if w["presentation"]["atLeast50Ms"]]
            nofreeze=[w for w in enough if not w["freezes"]]
            ranked=sorted(enough,key=lambda w:(w["presentation"]["atLeast50Ms"]/w["presentation"]["n"],
                                               w["presentation"]["p95"], w["presentation"]["max"]))
            result[str(seconds)]={"fullWindows":len(stats),"withCoverage":len(enough),"withAtLeast50Ms":len(active),
                "zeroFreezeWindows":len(nofreeze),"zeroFreezeWithGap":sum(w["presentation"]["atLeast50Ms"]>0 for w in nofreeze),
                "bestObserved":ranked[:2],"worstObserved":ranked[-2:],
                "aboveThresholdWindows":{str(ms):{
                    "count":sum(w["presentation"]["aboveMs"][str(ms)]>0 for w in enough),
                    "percent":round(100*sum(w["presentation"]["aboveMs"][str(ms)]>0 for w in enough)/len(enough),2)
                              if enough else None} for ms in THRESHOLDS_MS}}
            if seconds==1:
                signal=[w["presentation"]["atLeast50Ms"]/w["presentation"]["n"]
                        if w.get("presentation") and w["presentation"]["n"]>=8 else None for w in stats]
                half=len(signal)//2
                result[str(seconds)]["presentationLagCorrelation"]={str(lag):[autocorrelation(part,lag)
                    for part in (signal,signal[:half],signal[half:])] for lag in range(2,21)}
    result["cadence"]={"consecutivePairs":len(observed),"missingCallbacks":sum(v for _,v in omitted),
                      "nonpositiveDisplayTimePairs":nonpositive_display,
                      "presentation":summary([v[1] for v in observed]),"rtp":summary([v[2] for v in observed]),
                      "firstStageWithGapAtLeast50Ms":dict(stalled_stages)}
    result["telemetryLagCorrelation"]={key:{str(lag*1.5):[autocorrelation(series,lag),
      autocorrelation(series[:len(series)//2],lag),autocorrelation(series[len(series)//2:],lag)]
        for lag in (2,3,4,5,6,7,8,10,12)} for key in ("rttMs","iceFreshRttMs","jitterMs")
        if (series:=[row.get(key) for row in rows])}
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
