# Streaming latency root cause — 2026-12-09

## Verdict: is the benchmark correct?

The headline metric is **valid**; the per-component attribution published by
the previous session is **not**.

`scripts/qa-input-to-present.cjs` measures
`presentationTime - keydownEventAt`, where both values come from
`requestVideoFrameCallback` / `performance.now()` on the same browser timeline.
That is a legitimate *software input-to-present* measurement and is not
artificially inflated by marker scanning, canvas readback or the test loop.

What was wrong is the field previously named `dataChannelToReceiveMs`:

```js
dataChannelToReceiveMs: summary(trial.receiveTime - trial.sendAt)
```

`sendAt` is a `performance.now()` timestamp taken inside the instrumented
`RTCDataChannel.prototype.send`. `receiveTime` is the
`requestVideoFrameCallback` media-timeline receive timestamp of the **video
frame that carries the marker**. Those are two different quantities on two
different timelines:

1. `receiveTime` is the arrival time of the **video frame**, not the arrival
   time of the **input DataChannel message** on Windows.
2. `receiveTime` and `performance.now()` are not guaranteed to share an epoch,
   so even the arithmetic is only an approximation.

The previous handoff read this ~143.7 ms number as "DataChannel input to first
decoded response frame" and described it as transport delay. It is actually
**input send → response video frame arriving at the browser**, i.e. the entire
server pipeline plus one-way video transport. It never isolated the DataChannel.

The field is renamed `inputSendToVideoReceiveMs` with an explicit warning so
future runs cannot repeat the misattribution.

## Where the latency actually is

Clean 1440p run `dcf10d57-143c-4f2c-bf59-f3a27daf90ad`
(`docs/evidence/input-to-present-final-20261209T1136Z-1440p/`):

| Stage | Clock | P50 |
|---|---|---:|
| Total input-to-present | browser only | 170.3 ms |
| Input event → DataChannel send | browser only | 0.0 ms |
| Input send → response frame received | browser `receiveTime` | 143.7 ms |
| Frame received → presentation | browser only | 25.5 ms |
| Decode processing | browser only | 2.5 ms |
| Windows receive → injection end | QPC | 1.8 ms |
| Renderer event → D3D11 present | QPC | 16.2 ms |
| Present → capture → encode → RTP → network | **not collected** | — |

The server-side QPC stages are single-clock and reliable: input injection is
fast (1.8 ms) and render→present is exactly one 60 Hz frame (16.2 ms). The
browser-side frame-received→presented stage is small (25.5 ms) and dominated by
the 16.6 ms jitter buffer plus decode.

Subtracting the known intervals:

```text
143.7  input send → frame received
 - ~8   one-way input transport (RTT 16 ms)
 - 1.8  receive → inject end
 - ~8   inject → renderer event (application response)
 -16.2  renderer event → present
 - ~8   one-way video transport (RTT 16 ms)
 ≈ 101 ms left in WGC capture + GPU copy + NVENC + RTP packetization
```

The **dominant bottleneck is the capture/encode path, not the DataChannel**.
~100 ms is roughly six 60 Hz frame periods, which is exactly the signature of
stale frames sitting in the WGC frame pool and the NVENC/queue chain before
being encoded and sent. The previous agent spent a commit cycle trying to make
the input control channel unordered (later reverted); that target was
misplaced, because the input channel is not where the ~143 ms lives.

## Sunshine/WebRTC reference

`docs/WINDOWS_PILOT_SUNSHINE_EVALUATION.md` measured the same MacBook, same
network and the same style of command-to-estimated-display metric:

| Path | P50 | P95 | P99 |
|---|---:|---:|---:|
| Sunshine WebRTC, Chrome, 1080p60, 10 Mbps | ~90 ms | ~163 ms | ~180 ms |
| CloudGaming.ro, Chrome, 1440p60, direct UDP | 170.3 ms | 585.9 ms | 945.2 ms |

Sunshine uses the same NVENC H.264 P3 but a tighter capture → encode handoff
and its own playout queue that drops surplus frames. That is the architectural
gap we are closing in the browser path.

## Changes applied in this commit

1. `scripts/qa-input-to-present.cjs` — rename the misleading
   `dataChannelToReceive*` fields and document the clock-domain hazard.
2. `guest/windows/Test-QAWebRtc.ps1` — bound the WGC frame pool
   (`num-buffers=3`) on every `capture-api=wgc` branch.
3. `guest/windows/Test-QAWebRtc.ps1` — reduce NVENC CBR VBV window 350→150 kbit
   so the encoder does not hold several frames of smoothing buffer.
4. `tests/test_windows_vdd_canary.py` — keep the pipeline assertions in sync.

These are conservative, quality-preserving latency reductions. They are staged
on the canary; the stable `20261208T1628Z` release is untouched.

## What must happen before a new number is quoted

The final 1136Z run is missing `gta-pipeline-timing.log`, which is why every
`selectedToEncodeIn`, `encodeInToOut`, `encodeOutToParse`, `parseToRtp` stage
is `null` in `latency-breakdown.json`. A single fresh instrumented run that
collects that file (via `windows-seat-probe.py gta-pipeline-timing`) plus the
renderer log and input trace will pin the exact stage. That run also needs a
valid QA entitlement and, for the WAN figure, the owner MacBook CDP channel,
both of which are currently unavailable to this session.
