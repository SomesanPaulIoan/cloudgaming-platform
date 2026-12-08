# Direct 1440p browser qualification — 2026-12-08

Session: `a8636203-f2d3-41be-911e-1572ca13ff81`

Conditions:

- Rig 2 canary, RTX 4090;
- native VDD mode `2560x1440@60`;
- MacBook M1 Pro, Chrome 158, normal internet connection;
- direct WebRTC UDP, no Tailscale media transport;
- official Steam EULA surface;
- terms were not accepted.

Observed:

- peer and ICE connection state: `connected`;
- selected candidate pair: UDP `srflx/srflx`;
- decoded resolution: `2560x1440`;
- codec: H.264;
- packet loss: zero;
- dropped frames: zero at the final sample;
- RTT P50/P95: `17 ms` / `92 ms`;
- decode time P50/P95: `3.828 ms` / `4.294 ms`;
- first decoded frame: `154.802 s` after session request.

The EULA is a static surface, so its decoded FPS, bitrate, freezes and
presentation intervals are not gameplay performance values. The measured
presentation interval was P50 `51.7 ms`, P95 `151.4 ms`, P99 `182.6 ms`; these
figures record updates of the static authentication surface and must not be
reported as 1440p60 gameplay pacing.

`gameplay.png` contains the official EULA with a visible pointer and enabled
accept/decline controls. No legal action was taken.

The browser reports `powerEfficient: true` for the H.264 decode configuration.
Chrome did not expose a non-null per-frame `decoderImplementation`, so hardware
decode is supported by capability reporting but is not asserted from that
missing field alone.
