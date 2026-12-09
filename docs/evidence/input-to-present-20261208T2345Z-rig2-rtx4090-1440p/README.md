# MacBook software input-to-present — 2560x1440

Session: `237a6f9c-d00c-4d7c-9120-e10bb45573f6`

Configuration:

- Rig 2, RTX 4090, slot `warm01`
- Native `2560x1440`, H.264, adaptive 25 Mbps target
- Direct UDP, selected pair `srflx/srflx`
- Chrome on the owner MacBook M1 Pro, controlled through the existing
  Tailscale Chrome DevTools bridge
- Media used the MacBook's normal internet connection, not Tailscale
- `F12` entered through the production player DataChannel
- A unique eight-bit D3D11 marker identified the response frame
- Presentation time came from `requestVideoFrameCallback`

Result:

| Metric | Min | P50 | P95 | P99 | Max |
|---|---:|---:|---:|---:|---:|
| Software input-to-present | `93.2 ms` | `154.6 ms` | `310.4 ms` | `404.1 ms` | `444.4 ms` |
| Event to DataChannel | `0.0 ms` | `0.0 ms` | `0.1 ms` | `0.2 ms` | `0.3 ms` |
| DataChannel to decoded receive | `75.2 ms` | `121.6 ms` | `272.1 ms` | `368.8 ms` | `408.3 ms` |
| Receive to presentation | `2.9 ms` | `34.0 ms` | `47.6 ms` | `52.2 ms` | `55.0 ms` |
| Decoder processing | `1.4 ms` | `2.5 ms` | `3.5 ms` | `4.3 ms` | `4.6 ms` |

Valid samples: `200`; expired without a matching frame: `1`.

Media observations:

- Selected transport: direct UDP `srflx/srflx`
- Current RTT from the selected ICE pair: `42 ms`
- Video jitter: `10 ms`
- Jitter-buffer average: `21.0 ms`
- Frames decoded: `6311`
- Frames dropped: `0`
- Packets received/lost: `134247 / 0`
- Freeze count: `0`

Observed callback interval under the marker instrumentation was P50 `16.7 ms`,
P95 `33.3 ms`, P99 `33.7 ms`. The marker sampler itself consumed P50 `5.8 ms`
per callback, so this pacing figure is not a clean production-player pacing
measurement.

The result does **not** include physical keyboard scan, Wi-Fi transmission from
the keyboard, compositor scan-out to the Mac display, or photon emission. It is
software input-to-present latency, not physical input-to-photon latency.

The `50–60 ms` target was not met. The dominant interval was DataChannel input
to the first decoded frame carrying the response. RTT and jitter-buffer delay
are part of that path; decoder processing itself was only about `2.5 ms` P50.

