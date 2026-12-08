# Release 1628Z 19-GPU 1440p60 qualification

Release and commit under test:

```text
/opt/cloudgaming-windows-all-20261208T1628Z
commit da2a1e7b339150c12ad761078fb1e607fe8187b2
SHA256SUMS d757613269ac71b292294ee8edab545afcd5f86a8f8be00d0fdcdc4ec5c89c84
```

All 19 sessions decoded native H.264 `2560x1440` through direct UDP. The test
used the dynamic application-owned D3D11 swapchain, not GTA gameplay and not a
static EULA page. The complete per-slot table with startup, cleanup and Pearl
share acceptance is in [FLEET_QUALIFICATION.md](FLEET_QUALIFICATION.md).

Representative classes:

| Rig / slot | GPU | FPS P50/P95/P99 | RTT P50/P95/P99 | Decode P50/P95 | Loss / drop / freeze |
|---|---|---:|---:|---:|---:|
| Rig 1 `17` | RTX 4080 | `60.056 / 60.429 / 60.471` | `1 / 1 / 2 ms` | `6.538 / 7.047 ms` | `0 / 0 / 0` |
| Rig 2 `01` | RTX 4090 | `60.171 / 60.464 / 60.467` | `1 / 2 / 60 ms` | `6.395 / 6.967 ms` | `0 / 0 / 0` |
| Rig 3 `41` | RTX 5080 | `60.199 / 60.486 / 60.517` | `1 / 2 / 2 ms` | `7.212 / 7.589 ms` | `0 / 0 / 0` |
| Rig 4 `01` | RTX 5080 | `60.253 / 60.609 / 61.422` | `4 / 5 / 5 ms` | `7.123 / 7.668 ms` | `0 / 0 / 0` |

The Rig 2 RTT P99 is one isolated 60 ms sample; P50/P95 remained `1/2 ms`,
packet loss remained zero, and FPS did not drop.

`requestVideoFrameCallback` is unavailable in the QA Chromium build, so
browser presentation pacing is explicitly `NOT_MEASURED`. RTT is WebRTC
candidate-pair RTT, not input-to-display latency. The browser ran on the Rig 2
control host through the public `cloudgaming.ro` origin; this is not the
owner's MacBook Wi-Fi measurement.

Request-to-first-decoded-frame values include worker preparation and vary by
slot: Rig 1 `182.017 s`, Rig 2 `98.636 s`, Rig 3 `188.674 s`, Rig 4
`103.884 s`. They are not warm-start measurements.

All 19 raw browser reports and screenshots are stored in the per-slot
directories.
