# WGC 4 ms interval comparison

The same Rig 3 RTX 5080 slot, dynamic application-owned D3D11 1440p60
swapchain, H.264 sender and direct-UDP browser path were measured before and
after changing `IGraphicsCaptureSession5::MinUpdateInterval` from 16.666 ms to
4 ms. The only plugin code change was the interval immediate.

| Measurement | 16.666 ms | 4 ms |
|---|---:|---:|
| Decoded FPS P50/P95/P99 | `55.594 / 58.337 / 58.457` | `60.245 / 60.498 / 60.572` |
| Bitrate P50/P95 | `10.907 / 11.485 Mbps` | `11.900 / 12.563 Mbps` |
| Decode P50/P95 | `7.117 / 7.883 ms` | `7.503 / 8.412 ms` |
| RTT P50/P95/P99 | `1 / 3 / 3 ms` | `1 / 1 / 1 ms` |
| Packet loss | `0%` | `0%` |
| Frames dropped during sample | `0` | `0` |
| Freezes during sample | `0` | `0` |

Both sessions decoded native `2560x1440`. The 16.666 ms ceiling coalesced
occasional source intervals slightly shorter than 16.666 ms. A 4 ms ceiling
accepts every frame from the 60 Hz producer while DWM remains pinned to the
60 Hz path.

This is a dynamic synthetic WGC scene, not GTA gameplay. Browser presentation
pacing remains unmeasured because the QA Chromium build does not expose
`requestVideoFrameCallback`. RTT is WebRTC candidate-pair RTT and is not
input-to-display latency.

Evidence:

- `rig3-16ms/streaming-result.json`
- `rig3-16ms/gameplay.png`
- `rig3-4ms/streaming-result.json`
- `rig3-4ms/gameplay.png`
