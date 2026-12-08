# CloudGaming 19-GPU 1440p60 rollout qualification

Date: `2026-12-08`

Release:

```text
Path: /opt/cloudgaming-windows-all-20261208T1628Z
Runtime commit: da2a1e7b339150c12ad761078fb1e607fe8187b2
SHA256SUMS: d757613269ac71b292294ee8edab545afcd5f86a8f8be00d0fdcdc4ec5c89c84
Virtual Display Driver: 26.12.3
WGC GStreamer: 1.28.9
WGC interval plugin SHA-256:
13c9ada5fec2d8ad2f17adba3f6a1c3de047aa703ea8ef3d21b410b86eed8dc9
```

All four rigs use the same verified release. All 19 catalog services are
active. All 19 slots had a fresh `idle` heartbeat at the final audit, no active
session remained, and every current VM reported the 4 ms reviewed WGC plugin
hash through QGA.

The VDD is attached only for the customer session. During idle the inventory
falls back to Titan Virtual Display Studio at 1920x1080; this is expected and
is not evidence of the session resolution. Every browser result below decoded
native `2560x1440` from the active VDD pipeline.

## Per-slot results

The browser window was 30 seconds. All sessions used H.264 over direct UDP and
the dynamic application-owned D3D11 1440p60 source. `Warm` and `cleanup`
columns come from worker JSON timings. `First frame` includes worker startup,
profile preparation and stream setup, so it is not a warm-start metric.

| Rig / slot | GPU | FPS P50/P95/P99 | RTT P50/P95/P99 ms | Decode P50/P95 ms | Bitrate P50/P95 Mbps | Loss | Drop | Freeze | Warm s | Cleanup s | First frame s | Pearl share |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Rig 1 `17` | RTX 4080 | `60.056/60.429/60.471` | `1/1/2` | `6.538/7.047` | `11.496/12.029` | `0%` | `0` | `0` | `22.19` | `13.05` | `182.017` | accepted after `171.52 s` |
| Rig 1 `65` | RTX 4080 SUPER | `60.095/60.483/60.542` | `1/1/1` | `6.414/6.737` | `11.379/11.882` | `0%` | `0` | `0` | `25.53` | `11.71` | `165.432` | accepted after `206.02 s` |
| Rig 1 `b3` | RTX 4080 SUPER | `60.000/60.571/60.611` | `1/4/4` | `6.242/6.706` | `11.428/11.920` | `0%` | `0` | `0` | `26.00` | `12.70` | `103.134` | accepted after `229.04 s` |
| Rig 1 `b4` | RTX 4080 SUPER | `60.258/60.475/60.543` | `1/3/3` | `6.348/6.899` | `11.409/12.020` | `0%` | `0` | `0` | `28.82` | `13.98` | `189.003` | accepted after `338.80 s` |
| Rig 2 `01` | RTX 4090 | `60.171/60.464/60.467` | `1/2/60` | `6.395/6.967` | `11.504/11.978` | `0%` | `0` | `0` | `27.01` | `13.67` | `98.636` | accepted after `125.59 s` |
| Rig 2 `81` | RTX 4090 | `60.000/60.496/60.555` | `1/3/3` | `6.381/6.817` | `11.549/11.923` | `0%` | `0` | `0` | `30.85` | `12.78` | `106.308` | accepted after `347.00 s` |
| Rig 2 `82` | RTX 4090 | `60.000/60.574/60.599` | `1/3/3` | `6.523/7.080` | `11.432/11.953` | `0%` | `0` | `0` | `26.19` | `10.71` | `77.138` | accepted after `220.86 s` |
| Rig 2 `c1` | RTX 4090 | `60.051/60.537/60.581` | `1/2/2` | `5.919/6.611` | `11.490/11.838` | `0%` | `0` | `0` | `26.79` | `12.29` | `112.866` | accepted after `163.06 s` |
| Rig 2 `c2` | RTX 4090 | `60.241/60.459/60.515` | `1/4/4` | `6.549/6.977` | `11.618/12.155` | `0%` | `0` | `0` | `35.51` | `12.92` | `113.260` | accepted after `78.95 s` |
| Rig 3 `01` | RTX 5080 | `60.266/60.446/60.461` | `1/1/3` | `7.166/7.677` | `11.799/12.375` | `0%` | `0` | `0` | `25.78` | `12.68` | `169.846` | accepted after `181.60 s` |
| Rig 3 `41` | RTX 5080 | `60.199/60.486/60.517` | `1/2/2` | `7.212/7.589` | `11.789/12.391` | `0%` | `0` | `0` | `26.15` | `12.29` | `188.674` | phase `idle` revalidated after host reboot |
| Rig 3 `42` | RTX 5080 | `59.590/60.554/60.579` | `1/3/3` | `6.902/7.543` | `11.817/12.134` | `0%` | `0` | `0` | `36.09` | `12.39` | `205.100` | phase `idle` revalidated after host reboot |
| Rig 3 `81` | RTX 5080 | `59.944/60.517/60.549` | `1/1/1` | `7.159/7.867` | `11.793/12.097` | `0%` | `0` | `0` | `27.30` | `14.05` | `188.971` | accepted after `247.56 s` |
| Rig 3 `c1` | RTX 5080 | `60.080/60.491/60.519` | `1/1/1` | `7.034/7.414` | `11.749/12.081` | `0%` | `0` | `0` | `30.70` | `14.13` | `186.741` | accepted after `210.18 s` |
| Rig 4 `01` | RTX 5080 | `60.253/60.609/61.422` | `4/5/5` | `7.123/7.668` | `11.668/12.299` | `0%` | `0` | `0` | `30.43` | `12.61` | `103.884` | accepted after `326.09 s` |
| Rig 4 `41` | RTX 5080 | `60.149/60.541/60.548` | `3/7/7` | `6.908/7.611` | `11.764/12.274` | `0%` | `0` | `0` | `23.34` | `11.64` | `169.687` | accepted after `306.39 s` |
| Rig 4 `42` | RTX 5080 | `60.199/60.514/61.261` | `4/5/5` | `7.104/7.629` | `11.753/12.300` | `0.005%` | `0` | `0` | `35.43` | `13.75` | `168.976` | accepted after `218.51 s` |
| Rig 4 `81` | RTX 5080 | `60.080/60.485/60.591` | `3/4/4` | `7.274/7.602` | `11.800/12.281` | `0%` | `0` | `0` | `24.05` | `12.74` | `181.057` | accepted after `168.34 s` |
| Rig 4 `c1` | RTX 5080 | `60.173/60.481/60.493` | `3/6/6` | `7.184/7.830` | `11.716/12.285` | `0.081%` | `0` | `0` | `32.90` | `12.97` | `179.505` | accepted after `164.23 s` |

Status for each row: `STREAMING_1440P_QUALIFIED`. Fleet `READY` is not
declared until the remaining hardware isolation and gameplay gates below pass.

## What is proven

- Native `2560x1440` browser decode on all 19 GPU slots.
- Hardware H.264/NVENC path and direct UDP transport survived all classes:
  RTX 4080, RTX 4080 SUPER, RTX 4090 and RTX 5080.
- The WGC 4 ms plugin was present in all 19 current VMs at the final audit.
- Warm preparation was `22.19-36.09 s` for the qualified sessions.
- Cleanup was `10.71-14.13 s`.
- No new dropped frame or freeze appeared during the 30-second measurement on
  any slot.
- Every slot returned to durable `idle` after mining verification. Rig 3
  `41/42` required revalidation after the unplanned host reboot.
- There were no active customer or QA sessions at the final fleet audit.

## Not measured or not yet proven

- Browser presentation pacing is `NOT_MEASURED`: the QA Chromium build does not
  expose `requestVideoFrameCallback`.
- Server encode latency is `NOT_MEASURED` in browser RTCPeerConnection stats.
- Input-to-display latency is `NOT_MEASURED`; WebRTC RTT is not end-to-end
  input latency.
- These are dynamic synthetic scenes, not GTA gameplay. The Steam EULA and GTA
  remain owner-controlled gates.
- HEVC, AV1, physical controller input, audio recovery and forced TURN relay
  were not re-qualified in this rollout.
- The browser ran on the Rig 2 control host through the public origin. This is
  not a measurement from the owner's MacBook Wi-Fi.
- A→B→A physical profile/save/token isolation remains a separate launch gate.
- Rig 3 experienced an unplanned host reboot during one first attempt. The
  affected QA session was failed without billing, and the slot passed on a
  clean retry after recovery.

## Rollback

The runtime rollback pointers remain:

```text
Rig 1: /opt/cloudgaming-windows-all-20261208T0540Z
Rig 2: /opt/cloudgaming-windows-all-20261207T1825Z
Rig 3: /opt/cloudgaming-windows-all-20261208T0540Z
Rig 4: /opt/cloudgaming-windows-all-20261208T0540Z
```

Each guest also retains the stock GStreamer D3D11 rollback as
`gstd3d11.dll.stock-1.28.9`, SHA-256
`178489dbccb3e9dcc92db20875176dca1df71892a9b1787ab4342f0465250b96`.
