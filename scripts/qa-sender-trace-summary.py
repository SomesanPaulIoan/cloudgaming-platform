"""Summarize the disposable guest's sender trace using its monotonic clock."""
from bisect import bisect_left, bisect_right
import json
import math
import os
from pathlib import Path


trace = Path("/run/user") / str(os.getuid()) / "pcg-frame-trace.tsv"
records = {}
ready = {}
dequeued = {}
bridge = {}
sent_unmatched = 0
callbacks = {}
callback_entries = {}
bridge_done = {}
send_calls = {}
send_returns = {}
loop_stalls = []
gc_pauses = []
slow_callbacks = []
reference_outcomes = {"bridge_discard": 0, "bridge_wait_reference": 0}
for line in trace.read_text().splitlines():
    stage, captured, at, *fields = line.split("\t")
    captured, at = int(captured), int(at)
    if stage in reference_outcomes:
        reference_outcomes[stage] += 1
    elif stage == "callback":
        callbacks[captured] = (int(fields[0]), at)
        if len(fields) > 2:
            callback_entries[captured] = int(fields[2])
    elif stage == "bridge_done":
        bridge_done[captured] = (at, *map(int, fields))
    elif stage == "send_call":
        send_calls[captured] = at
    elif stage == "send_return":
        send_returns[captured] = (at, bool(int(fields[1])))
    elif stage == "loop":
        loop_stalls.append(int(fields[0]) / 1e6)
    elif stage == "gc":
        gc_pauses.append(int(fields[0]) / 1e6)
    elif stage == "loop_callback":
        wall, cpu, name = fields
        slow_callbacks.append((int(wall), int(cpu), name))
    elif stage == "bridge":
        bridge[captured] = (at, *map(int, fields))
    elif stage == "dequeue":
        dequeued[captured] = at
    elif stage == "ready":
        ready[captured] = at
    elif stage == "enqueue":
        timestamp, start, end = map(int, fields)
        records[captured] = [timestamp, start, end, at, None]
    elif stage == "sent":
        if captured in records:
            records[captured][4] = at
        else:
            sent_unmatched += 1


def percentiles(values):
    values = sorted(values)
    return {f"p{p}": round(values[math.ceil(len(values) * p / 100) - 1], 3)
            for p in (50, 95, 99, 99.9, 100)} if values else None


rows = sorted(records.items())
wire = sorted((row[4], row[0]) for _, row in rows if row[4] is not None)
wire_gaps = [((right[0] - left[0]) / 1e6, left[1], right[1])
             for left, right in zip(wire, wire[1:])]
capture_gaps = [((right[0] - left[0]) / 1e6, left[1][0], right[1][0])
                for left, right in zip(rows, rows[1:])]


def gaps_over_threshold(gaps):
    return {str(ms): sum(gap[0] >= ms for gap in gaps) for ms in (35, 50, 80, 150)}


capture_by_rtp = {row[0]: captured for captured, row in rows}
bridge_captures = sorted(bridge)


def worst(gaps):
    results = []
    for ms, left, right in sorted(gaps, reverse=True)[:10]:
        before, after = capture_by_rtp[left], capture_by_rtp[right]
        result = {"gapMs": round(ms, 2), "before": left, "after": right,
                  "captureIntervalMs": round((after - before) / 1e6, 2),
                  "rtpDeltaMs": round(((right - left) % 2**32) / 90, 2)}
        if bridge_captures and after > before:
            result["bridgeFramesBetween"] = (
                bisect_left(bridge_captures, after) - bisect_right(bridge_captures, before)
            )
        results.append(result)
    return results

print(json.dumps({
    "nativeEncodeEndToCallbackPostMs": percentiles((callbacks[captured][0] - row[2]) / 1e6
                                                    for captured, row in bridge.items() if captured in callbacks),
    "nativeEncodeEndToPythonEntryMs": percentiles((callback_entries[captured] - row[2]) / 1e6
                                                   for captured, row in bridge.items()
                                                   if captured in callback_entries),
    "pythonEntryToAsyncioPostMs": percentiles((callbacks[captured][0] - at) / 1e6
                                               for captured, at in callback_entries.items()),
    "asyncioPostToRunMs": percentiles((run - posted) / 1e6 for posted, run in callbacks.values()),
    "bridgeSetDataMs": percentiles((done[0] - bridge[captured][0]) / 1e6
                                    for captured, done in bridge_done.items() if captured in bridge),
    "bridgeDropCounterIncrements": sum(done[4] - done[1] for done in bridge_done.values()),
    "bridgeBudgetDropCounterIncrements": sum(done[5] - done[2] for done in bridge_done.values()),
    "lastPacketTransportCallMs": percentiles((send_returns[captured][0] - called) / 1e6
                                              for captured, called in send_calls.items()
                                              if captured in send_returns),
    "lastPacketRejected": sum(not sent for _, sent in send_returns.values()),
    "eventLoopLagAbove5Ms": percentiles(loop_stalls),
    "eventLoopLagSamplesAbove5Ms": len(loop_stalls),
    "gcPausesAbove1Ms": percentiles(gc_pauses),
    "gcPausesSamplesAbove1Ms": len(gc_pauses),
    "referenceRecovery": reference_outcomes,
    "loopProfile": Path("/run/browser-seed/qa-loop-profile").is_file(),
    "slowCallbacksAbove8Ms": len(slow_callbacks),
    "largestCallbacks": [{"wallMs": round(wall/1e6, 3), "cpuMs": round(cpu/1e6, 3), "name": name}
                         for wall, cpu, name in sorted(slow_callbacks, reverse=True)[:10]],
    "bridgePreservePending": Path("/run/browser-seed/qa-bridge-preserve").is_file(),
    "pacerCreditRefresh": Path("/run/browser-seed/qa-pacer-accrue").is_file(),
    "bridgePreservesPendingReference": Path("/run/browser-seed/qa-bridge-preserve").is_file(),
    "bridgeVideoFrames": len(bridge),
    "bridgeFramesWithoutRtpEnqueue": len(bridge.keys() - records.keys()),
    "bridgeCaptureGapMs": percentiles((after - before) / 1e6
                                        for before, after in zip(bridge_captures, bridge_captures[1:])),
    "enqueued": len(rows),
    "sent": len(wire),
    "sentUnmatched": sent_unmatched,
    "captureToEncodeStartMs": percentiles((row[1] - captured) / 1e6 for captured, row in rows),
    "encodeMs": percentiles((row[2] - row[1]) / 1e6 for _, row in rows),
    "encodeEndToEventLoopMs": percentiles((row[0] - row[2]) / 1e6 for row in bridge.values()),
    "eventLoopToTrackDequeueMs": percentiles((dequeued[captured] - bridge[captured][0]) / 1e6
                                              for captured in dequeued.keys() & bridge.keys()),
    "encodeEndToTrackDequeueMs": percentiles((dequeued[captured] - row[2]) / 1e6
                                              for captured, row in rows if captured in dequeued),
    "trackDequeueToPackedMs": percentiles((ready[captured] - dequeued[captured]) / 1e6
                                           for captured in ready.keys() & dequeued.keys()),
    "encodeEndToSenderReadyMs": percentiles((ready[captured] - row[2]) / 1e6
                                                for captured, row in rows if captured in ready),
    "senderReadyToEnqueueMs": percentiles((row[3] - ready[captured]) / 1e6
                                             for captured, row in rows if captured in ready),
    "encodeEndToEnqueueMs": percentiles((row[3] - row[2]) / 1e6 for _, row in rows),
    "enqueueToLastPacketMs": percentiles((row[4] - row[3]) / 1e6
                                          for _, row in rows if row[4] is not None),
    "capturedFrameGapMs": percentiles(gap[0] for gap in capture_gaps),
    "capturedFrameGapCounts": gaps_over_threshold(capture_gaps),
    "worstCapturedFrameGaps": worst(capture_gaps),
    "onWireFrameGapMs": percentiles(gap[0] for gap in wire_gaps),
    "onWireFrameGapCounts": gaps_over_threshold(wire_gaps),
    "worstOnWireFrameGaps": worst(wire_gaps),
    "rtpTimestampsTail": [row[0] for _, row in rows[-300:]],
}))
