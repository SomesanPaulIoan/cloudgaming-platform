# Clean 1440p input-to-present sample — 2026-12-09 11:36 UTC

Session `dcf10d57-143c-4f2c-bf59-f3a27daf90ad`, Rig 2 RTX 4090, release
`20261209T1112Z` (the media pipeline is unchanged in the final `1124Z`
candidate; `1124Z` adds SYSTEM-side firewall preauthorization).

The benchmark used the real MacBook Chrome instance through the administration
CDP channel, while WebRTC media used the MacBook's normal internet path. It
used H.264, direct UDP, native WGC capture and NVENC.

| Field | Result |
|---|---:|
| Resolution | `2560x1440` |
| Valid / expired samples | `200 / 1` |
| Input-to-present P50/P95/P99 | `170.3 / 585.9 / 945.2 ms` |
| Input-to-present min/max | `109.9 / 1041.9 ms` |
| Decode P50/P95/P99 | `2.5 / 4.5 / 5.7 ms` |
| Selected-pair RTT | `16 ms` |
| Jitter buffer (sample) | `16.63 ms` |
| Packet loss / dropped / freezes | `0 / 0 / 0` |
| Frame pacing P50/P95/P99 | `16.7 / 25.1 / 41.6 ms` |
| Clean pacing P50/P95/P99 | `16.7 / 18.7 / 22.9 ms` |

`input-to-present.json` is the raw result. `latency-breakdown.json` joins the
renderer QPC event/present timestamps and the Windows input timing trace. The
server-side receive-to-injection P50 was `1.813 ms` and renderer
event-to-present P50 was `16.235 ms`. The remaining mean delay is dominated by
the capture/encode/network interval, not Windows input injection.

This is software input-to-present, not physical input-to-photon. The requested
sub-100 ms target was not reached, so this run is evidence of a working and
stable stream rather than a premium-latency qualification.
