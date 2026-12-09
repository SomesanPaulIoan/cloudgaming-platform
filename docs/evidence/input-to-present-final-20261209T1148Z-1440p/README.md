# Lossy-network 1440p comparison — 2026-12-09 11:48 UTC

Session `7d332f70-d817-430c-ad68-e81830b80101` used the same MacBook Chrome,
normal internet path and production direct-UDP WebRTC pipeline.

| Field | Result |
|---|---:|
| Resolution | `2560x1440` |
| Valid / expired samples | `200 / 2` |
| Input-to-present P50/P95/P99 | `169.4 / 656.9 / 776.6 ms` |
| Selected-pair RTT | `24 ms` |
| Packet loss | `6324` packets reported lost |
| Dropped frames | `66` |
| Freeze count / duration | `11 / 10075 ms` |
| Decode P50 | `2.75 ms` |
| Jitter buffer (sample) | `27.79 ms` |

This run is deliberately kept as a separate adverse result. It is not pooled
with the clean run and is not evidence of stable premium performance. The
packet loss and freezes demonstrate that browser presentation and codec
latency are not the only failure modes; network loss must be handled by
adaptive bitrate and jitter policy without accumulating queue delay.
