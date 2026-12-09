# MacBook software input-to-present — 1920x1080

Session: `36dfa819-92c6-4a69-98bc-7184de9ad852`

Configuration:

- Rig 2, RTX 4090, slot `warm01`
- Native `1920x1080`, H.264, 25 Mbps target
- Direct UDP, selected pair `srflx/srflx`
- Chrome on the owner MacBook M1 Pro, controlled through the existing
  Tailscale Chrome DevTools bridge
- Media used the MacBook's normal internet connection, not Tailscale
- The same production DataChannel input and `requestVideoFrameCallback`
  marker method as the 1440p run

Result:

| Metric | Min | P50 | P95 | P99 | Max |
|---|---:|---:|---:|---:|---:|
| Software input-to-present | `95.4 ms` | `142.0 ms` | `284.4 ms` | `335.4 ms` | `445.3 ms` |
| DataChannel to decoded receive | `68.5 ms` | `110.0 ms` | `245.1 ms` | `301.8 ms` | `397.0 ms` |
| DataChannel to presentation | `95.3 ms` | `141.9 ms` | `284.4 ms` | `335.3 ms` | `445.2 ms` |
| Receive to presentation | `2.3 ms` | `29.9 ms` | `48.5 ms` | `50.1 ms` | `53.9 ms` |
| Decoder processing | `1.2 ms` | `2.0 ms` | `2.8 ms` | `3.5 ms` | `4.1 ms` |

Valid samples: `200`; expired without a matching frame: `1`.

Media observations:

- Current RTT from the selected ICE pair: `39 ms`
- Video jitter: `6 ms`
- Jitter-buffer average: `19.7 ms`
- Frames decoded: `5978`
- Frames dropped: `0`
- Packets received/lost: `90564 / 0`
- Freeze count: `0`

Observed callback interval under instrumentation was P50 `16.7 ms`, P95
`33.3 ms`, P99 `34.2 ms`. Marker scanning consumed P50 `4.5 ms` per callback;
this is not a clean production-player pacing run.

The result is software input-to-present latency and excludes physical
input-to-photon components.

The `50–60 ms` target was not met. The dominant interval was DataChannel input
to the first decoded response frame, not decoding. The 1080p result was only
`12.6 ms` better than 1440p at P50.

