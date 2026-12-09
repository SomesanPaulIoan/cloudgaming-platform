# CloudGaming.ro streaming performance — 2026-12-07

## Update 2026-12-09 12:00 UTC — canary auth fixed; latency target still open

The final canary is `/opt/cloudgaming-windows-all-20261209T1124Z`,
`SHA256SUMS` SHA-256
`b14e967ebc1ffa0b5acc767b5d621ec37e8a559ba9f8020a68558dee017c4367`.
Only `warm01` was restarted on this candidate; the other 18 running slots were
not mass-restarted. Stable rollback remains
`/opt/cloudgaming-windows-all-20261208T1628Z`, SHA-256
`d757613269ac71b292294ee8edab545afcd5f86a8f8be00d0fdcdc4ec5c89c84`.

The real owner-profile test now reaches the localized official Steam login
surface. Session `71630e0b-d076-4d28-824c-75e365f68e09` decoded native
`2560x1440` login frames, reported `21 ms` selected-pair RTT, `2.365 ms`
jitter-buffer delay at sample time, and sent a pointer click through the
production DataChannel. The Windows certificate/firewall prompt is gone after
preauthorizing the exact PowerShell WebRTC UDP port from SYSTEM. No legal
terms or credentials were submitted. First decoded login frame was `189548 ms`;
this is not a gameplay result.

The clean 1440p input-to-present run is
`docs/evidence/input-to-present-final-20261209T1136Z-1440p/`:

| Metric | BEFORE (2026-12-08) | AFTER clean 2026-12-09 |
|---|---:|---:|
| Input-to-present P50 | `154.6 ms` | `170.3 ms` |
| P95 | `310.4 ms` | `585.9 ms` |
| P99 | `404.1 ms` | `945.2 ms` |
| Valid / expired | `200 / 1` | `200 / 1` |
| RTT | `42 ms` | `16 ms` |
| Decode P50 | `2.5 ms` | `2.5 ms` |
| Jitter buffer | `21.0 ms` | `16.63 ms` |
| Loss / dropped / freeze | `0 / 0 / 0` | `0 / 0 / 0` |
| Frame pacing P50/P95/P99 | `16.67 / 75.8 / 116.8 ms` | `16.7 / 25.1 / 41.6 ms` |

The clean run did not meet the premium target. Windows receive-to-injection
was `1.813 ms` P50 and renderer event-to-present was `16.235 ms` P50; the
remaining interval is still dominated by capture/encode/network and transport
scheduling. A second 200-sample run on the same final media configuration
(`7d332f70-d817-430c-ad68-e81830b80101`) observed `6324` reported lost packets,
`66` dropped frames, `11` freezes and `10.075 s` total freeze duration. It is
preserved separately and must not be pooled with the clean result.

The 45-state startup state machine, Steam content preflight, official
Steam→Rockstar launch path, failure-window rejection, exact auth-surface
pointer scoping, WGC 4 ms capture, direct UDP, and 1440p native NVENC remain in
the candidate. The warm profile preparation observed `23.37–27.14 s` for
synthetic leases; auth request-to-first-frame remains much longer and was not
reduced to the 30–45 second target.

Final Rig 2 Pearl audit after the canary session returned `5/5`
`MINER_SHARE_ACCEPTED`; the same audit on Rig 1, Rig 3 and Rig 4 returned
`4/4`, `5/5` and `5/5` accepted shares. No active sessions remained at the
audit point. These receipts prove mining recovery, not gameplay qualification
on the final canary.

## Update 2026-12-09 — GTA launch hardening and measured MacBook latency

The failed owner session `bf14b39d-ee5d-4639-a1ea-ba9dd2029955` was traced to
six separate stream/launch defects:

- Steam reported `Update Required` for a `52.6 MB` update after the user had
  already been placed in Steam.
- The EULA was rendered inside the full Steam client, whose library controls
  remained reachable.
- The automatic fallback launched `GTA5_Enhanced.exe -nobattleye` directly.
- That process opened `ERR_NO_LAUNCHER`, but the capture path treated the
  executable/window as a possible game surface.
- Hardware-render readiness expired after approximately nine seconds.
- Failed NVMe cleanup retained QEMU block node `pcg-warm-game`.

The candidate implementation now:

- waits on the AppManifest, content-log state and Steam update byte counters
  before exposing the game surface;
- rejects `ERR_*`, crash, non-responding and terminal error windows;
- keeps the same session and WebRTC generations across official
  Steam/Rockstar launch handoff;
- never automatically falls back to the direct GTA executable;
- removes `-nobattleye` from the official and dead direct-launch paths;
- permits up to 45 seconds when hardware rendering is still progressing, while
  failing immediately on terminal evidence;
- makes every authentication surface keyboard-only and blocks
  Ctrl/Alt/Meta shortcut combinations in the input controller;
- gives the capture sender three controlled recovery attempts;
- takes the NVMe overlay offline in the guest before `device_del`, then waits
  up to 60 seconds for `blockdev-del`.

Targeted suite: `81` tests OK, `1` skipped. The patched PowerShell files were
also parsed inside Windows. The reviewed static D3D11 marker executable has
SHA-256
`0550547f9135403ec364853c817c62009611efc2530c1c48b77480920698b36e`.

The real owner-profile GTA surface test did **not** reach a frame. Session
`911ec76d-9405-418b-853e-bb30a5c0794a` reached `PREPARING_STREAM`, but no
approved Steam authentication or game window appeared within the guarded
deadline. No EULA was accepted and no credentials were submitted. Therefore
EULA visibility/interactivity remains **NOT VALIDATED** on this candidate.

Candidate canary release on Rig 2 `warm01`:

```text
/opt/cloudgaming-windows-all-20261209T0005Z
SHA256SUMS e567d309f589522b296aa4afbb8cf3bdd0f96c553d2b315845feb32c9d791174
```

The same candidate tree was staged on Rig 4 and only the previously stale
Rig 4 slot `41` was restarted on it. That restart cleared the retained
`pcg-warm-game` block node. A final audit at `01:03 UTC` found all `19/19`
slots `idle` with fresh heartbeats (oldest `10 s`). The other 17 running slots
remain on stable `20261208T1628Z`; full rollout is intentionally blocked
pending real GTA/EULA validation.

The follow-up Pearl audit initially returned `18/19` accepted shares. Rig 1
slot `65` had an `idle` handoff but the Windows console still belonged to the
previous interactive profile, so `CheckShare` correctly failed closed. Only
slot `65` was restarted; it remained `MINER_SHARE_PENDING` during the first
bounded check and then returned `MINER_SHARE_ACCEPTED`. The final heartbeat
audit found Rig 1 `4/4`, Rig 2 `5/5`, Rig 3 `5/5` and Rig 4 `5/5` idle with no
active sessions, for `19/19` accepted Pearl shares and `19/19` fresh slots.

### MacBook software input-to-present

The benchmark used the MacBook's real Chrome, normal internet media path and
the production player input DataChannel. A unique eight-bit marker was rendered
by a native D3D11 swapchain and detected through
`requestVideoFrameCallback`. The numbers are software input-to-present values,
not physical input-to-photon and not RTT.

| Configuration | Valid / expired | Min | P50 | P95 | P99 | Max |
|---|---:|---:|---:|---:|---:|---:|
| `2560x1440`, H.264, direct UDP | `200 / 1` | `93.2 ms` | `154.6 ms` | `310.4 ms` | `404.1 ms` | `444.4 ms` |
| `1920x1080`, H.264, direct UDP | `200 / 1` | `95.4 ms` | `142.0 ms` | `284.4 ms` | `335.4 ms` | `445.3 ms` |

At 1440p the measured decoder-processing P50/P95/P99 was
`2.5/3.5/4.3 ms`; at 1080p it was `2.0/2.8/3.5 ms`. Current selected-pair RTT
was `42 ms` at 1440p and `39 ms` at 1080p. Both runs had zero packet loss,
zero dropped frames and zero freezes. The dominant latency interval was
DataChannel input to the first decoded response frame:
`121.6 ms` P50 at 1440p and `110.0 ms` P50 at 1080p.

The `50–60 ms` total-latency target was not met. The result does not include
physical keyboard scan or display photon emission. Evidence:

- `docs/evidence/input-to-present-20261208T2345Z-rig2-rtx4090-1440p/`
- `docs/evidence/input-to-present-20261209T0032Z-rig2-rtx4090-1080p/`

Implementation commits for the tagged canary are `ad9991b`, `5a94d58`,
`5f52bc6`, `2bcd86a`, `30f5333`, `15192a8`, `9cb96a4`, `2c96143`,
`8734fef`, `fcdb4e4` and `43177d6`. Tag:
`streaming-performance-20261209-p0-canary`.

### Measured startup and cleanup

The valid 1440p synthetic session reported warm preparation stages:
`lease 0.01 s`, `seat 18.07 s`, `guest 46.04 s`, `virtual display 63.70 s`,
`DWM 69.85 s`, `stream state 69.94 s`. Browser request-to-first-decoded-frame
was `100.714 s`. Cleanup was `13.00 s`.

The 1080p session reported `24.60 s` through guest preparation and
`91.005 s` browser request-to-first-decoded-frame. This excludes GTA launcher
and authentication time. These measurements do not satisfy the `20–30 s`
warm or `<60 s` first-frame targets.

Rollback remains:

```text
/opt/cloudgaming-windows-all-20261208T1628Z
SHA256SUMS d757613269ac71b292294ee8edab545afcd5f86a8f8be00d0fdcdc4ec5c89c84
```

## Update 2026-12-08 16:50 UTC — 4 ms WGC interval removes frame coalescing

The DWM fix removed the 30 FPS ceiling, but a 16.666 ms WGC minimum update
interval still coalesced occasional producer intervals slightly shorter than
one 60 Hz frame. The same Rig 3 RTX 5080 slot and dynamic D3D11 swapchain were
measured with a 4 ms interval:

| Metric | 16.666 ms | 4 ms |
|---|---:|---:|
| Decoded FPS P50/P95/P99 | `55.594 / 58.337 / 58.457` | `60.245 / 60.498 / 60.572` |
| Bitrate P50/P95 | `10.907 / 11.485 Mbps` | `11.900 / 12.563 Mbps` |
| Decode P50/P95 | `7.117 / 7.883 ms` | `7.503 / 8.412 ms` |
| RTT P50/P95/P99 | `1 / 3 / 3 ms` | `1 / 1 / 1 ms` |
| Loss / drop / freeze | `0% / 0 / 0` | `0% / 0 / 0` |

The reviewed 4 ms plugin is
`guest/windows/assets/gstd3d11-wgc-1.28.9-4ms.dll`, SHA-256
`13c9ada5fec2d8ad2f17adba3f6a1c3de047aa703ea8ef3d21b410b86eed8dc9`.
The stock rollback DLL is preserved and checked by the installer.

Final representative release `20261208T1628Z` results:

| Rig / slot | GPU | FPS P50/P95/P99 | RTT P50/P95/P99 |
|---|---|---:|---:|
| Rig 1 `17` | RTX 4080 | `60.056 / 60.429 / 60.471` | `1 / 1 / 2 ms` |
| Rig 2 `01` | RTX 4090 | `60.171 / 60.464 / 60.467` | `1 / 2 / 60 ms` |
| Rig 3 `41` | RTX 5080 | `60.199 / 60.486 / 60.517` | `1 / 2 / 2 ms` |
| Rig 4 `01` | RTX 5080 | `60.253 / 60.609 / 61.422` | `4 / 5 / 5 ms` |

All four sessions reported zero packet loss, zero dropped frames during the
sample and zero freezes during the sample. The Rig 2 RTT P99 was one isolated
60 ms sample while P50/P95 remained `1/2 ms`.

This remains a dynamic synthetic WGC scene, not GTA gameplay. Browser
presentation pacing is unmeasured because the QA Chromium build lacks
`requestVideoFrameCallback`. RTT is not input-to-display latency. The browser
was on the Rig 2 control host, not the owner's MacBook Wi-Fi.

Evidence:

- `docs/evidence/wgc-4ms-comparison-20261208/`
- `docs/evidence/qualification-1440p60-release-1628Z-20261208/`

The rolling rollout completed on all 19 GPUs. The final QGA audit found the
reviewed 4 ms plugin in every VM, all 19 services active from release `1628Z`,
fresh heartbeats for all slots and no active sessions. The VDD is attached for
customer sessions and intentionally falls back to Titan while idle. The full
19-row qualification table, cleanup/share observations and remaining gates are
in
`docs/evidence/qualification-1440p60-release-1628Z-20261208/FLEET_QUALIFICATION.md`.

## Update 2026-12-08 13:10 UTC — native WGC capture reached 60 FPS

The remaining 30 FPS capture limit was in DWM composition, not in VDD mode
enumeration, WGC candidate exchange, NVENC, WebRTC, or the browser decoder.
The reviewed `IGraphicsCaptureSession5` call was available and
`put_MinUpdateInterval` returned `S_OK`, but DWM continued to deliver one frame
per 33.33 ms. An application-owned D3D11 flip-model swapchain reproduced the
same 30 FPS ceiling, so this was not specific to the GStreamer test window.

Setting `DWMFRAMEINTERVAL=15` and restarting the existing headless DWM process
changed delivery to a stable 58-60 FPS in the idle test. Portable-profile
logon creates another DWM lifecycle, so the final path also pins an explicit
16.666 ms WGC update interval and reloads DWM after VDD attachment. The
reviewed LGPL plugin source patches and stock rollback DLL are versioned under
`guest/windows/qa-patches/` and `guest/windows/assets/`.

Native WGC capture, 2560x1440, stock plugin:

| Observation | Result |
|---|---:|
| Renderer | D3D11 test source, 59-60 presents/s |
| WGC source | explicit 60/1 D3D11 caps |
| Capture width/height | 2560x1440 |
| Dropped capture buffers | 0 |

End-to-end customer transport through the normal browser player:

| Metric | Measured result |
|---|---:|
| Session | `2e2cb7bd-bdec-413b-9a1c-dca15378c7fc` |
| Resolution | 2560x1440 |
| Codec | H.264 |
| Decoded FPS P50/P95 | 58.394 / 60.030 |
| Bitrate P50/P95 | 11.286 / 11.892 Mbps |
| Decode P50/P95 | 6.496 / 6.831 ms |
| RTT P50/P95 | 1 / 3 ms |
| Packet loss | 0% |
| Freeze count | 0 |
| Frames dropped | 0 |

The session used the synthetic dynamic image, not GTA. The 57.595 s
request-to-first-decoded-frame value includes worker setup and is not a
platform warm-start measurement. Browser presentation callbacks were
unavailable, so presentation pacing remains unmeasured.

Evidence:

- `docs/evidence/qualification-1440p60-rig2-wgc-lifecycle-20261208T1503Z/streaming-result.json`
- `docs/evidence/qualification-1440p60-rig2-wgc-lifecycle-20261208T1503Z/gameplay.png`

The production bootstrap now persists the limit in both the documented
Terminal Services path and the DWM path, then restarts DWM once per Windows
profile lifecycle after VDD attachment. It installs the reviewed WGC plugin
with an exact SHA-256 check and preserves `gstd3d11.dll.stock-1.28.9` for
rollback. The QA renderer is now a small application-owned D3D11 flip-model
swapchain; `d3d11videosink` remained capped at 30 FPS under WGC even though
its own framebuffer loop was rendering at 60 FPS.

Rollback to the prior 1080p path is unchanged. To remove only the DWM override:

```powershell
Remove-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations' `
  -Name DWMFRAMEINTERVAL -ErrorAction SilentlyContinue
Remove-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\Dwm' `
  -Name DWMFRAMEINTERVAL -ErrorAction SilentlyContinue
Stop-Process -Name dwm -Force
```

## Update 2026-12-08 — direct 1440p transport qualified on the canary

Direct WebRTC now works from the external MacBook through the normal internet
path. The isolated Rig 2 RTX 4090 canary selected UDP `srflx/srflx`, reached
`connectionState=connected`, and the browser decoded native H.264 frames at
`2560x1440`. Tailscale forwarded only Chrome DevTools administration and was not
used as the media transport.

The P0 regression was authorization ordering. Browser ICE checks reached the
rig before the sender installed the dynamic `browser_ip` permission. The checks
created a conntrack entry that bypassed later DNAT, so accepting the SDP answer
did not create a media path. The sender now installs permission from the
already authenticated browser IPv4 as soon as it polls the published offer,
before the browser receives that offer and sends connectivity checks.

Two isolated canary sessions produced this result:

| Observation | Before this correction | After this correction |
|---|---|---|
| Peer state after answer | `connected=false` | `connected` |
| ICE state | repeated generations | `connected` on generation 2 |
| Selected pair | none | UDP `srflx/srflx` |
| Inbound DNAT counter | zero | nonzero |
| Browser video | no frame | native `2560x1440` |
| Video codec | none | H.264 |
| Packet loss | unmeasurable | `0%` |
| Dropped frames, final sample | unmeasurable | `0` |
| RTT P50/P95 | unmeasurable | `17 / 92 ms` |
| Decode P50/P95 | unmeasurable | `3.828 / 4.294 ms` |
| Warm preparation | `49.13–55.76 s` | `44.26–47.57 s` |
| Cleanup | `42–43 s` | `28.14–33.64 s` |
| First decoded frame | none | `154.802 s` from request |

The first frame figure includes the complete GTA session preparation, official
Steam authentication-window selection, sender startup, ICE and the static EULA
surface. It is not a gameplay-load time.

The EULA was visible with a moving pointer and enabled accept/decline controls.
Terms were not accepted. Because the surface is static, its decoded FPS,
bitrate, freeze count and presentation spacing are not gameplay measurements:

- decoded updates P50: approximately `13 FPS`;
- presentation interval P50/P95/P99: `51.7 / 151.4 / 182.6 ms`;
- freezes observed: `6` on the static authentication surface.

Actual GTA gameplay FPS, capture latency, NVENC latency, input-to-display
latency, 60 FPS pacing, reconnect and gameplay codec fallback remain
unmeasured until the legal EULA is accepted by the owner or an already-approved
QA profile is used.

Evidence:

- `docs/evidence/vdd-1440p-direct-pacing-20261208T0502Z/streaming-result.json`
- `docs/evidence/vdd-1440p-direct-pacing-20261208T0502Z/gameplay.png`
- `docs/evidence/vdd-1440p-direct-pacing-20261208T0502Z/README.md`

### Canary release and startup correction

The active isolated canary release is:

```text
/opt/cloudgaming-windows-all-20261208T0450Z
SHA256SUMS SHA-256:
0b3da864a0e5a0cfbf3617fc3a85ad40b3b431ab83413912e73bec5e135c5a31
```

Git tag: `streaming-performance-20261208-direct-1440p`

The release adds early ICE authorization, bounds asynchronous NVMe retirement,
and keeps the verified, disposable GTA prewarm overlay attached for the first
customer lease. The old startup path mounted the overlay, used it only for
prerequisite installation, then tried to remove a still-mounted NVMe device;
Windows never completed that unplug and worker startup failed. Reusing that
overlay removes the invalid detach and provides the first lease with a warm
library.

The pipeline trace for the successful native-1440p lease was:

```text
seat ready: 17.65 s
guest ready: 64.46 s
virtual display ready: 83.60 s
stream state ready: 83.69 s
warm preparation: 44.26 s
```

The second lease measured `47.57 s` warm preparation because it created a new
overlay. The 20–30 second target is not met. The remaining cost is dominated by
the safe portable-profile console transition and customer guest preparation;
those steps were not weakened or skipped.

The VDD transition order now works for the exercised idle-to-customer and
customer-to-idle cycle: VDD remains dormant during console transitions, attaches
after customer logon, and is removed before cleanup. A full two-customer A→B→A
isolation test is still required.

### Fixed canary stream configuration

The validated path uses:

| Stage | Configuration |
|---|---|
| Capture | native WGC through `d3d11screencapturesrc` |
| Surface | native `2560x1440@60`, D3D11 memory |
| Conversion | `d3d11convert` without a GPU→CPU readback |
| Encoder | hardware `nvd3d11h264enc` |
| NVENC preset | `p3`, B-frames `0`, lookahead `0`, GOP `60`, zero latency |
| Rate control | CBR with a bounded VBV buffer |
| RTP | zero-latency aggregation, exact slot UDP port `51002` |
| Signaling | GStreamer `webrtcsink` with dynamic, exact browser endpoint permission |
| Codec | H.264 |

HEVC and AV1 are not active defaults. They will remain unqualified until codec
negotiation, decoder capability, latency and dropped-frame results are measured
with the same topology.

### Rollback

This work did not change the stable production 1080p release or
`/opt/cloudgaming-windows-all-current`. To stop the isolated canary and return
its GPU to mining:

```bash
sudo systemctl stop pcg-v2-warm82-vdd-canary.service
```

The stable 1080p fallback remains available and unchanged.

## Scope and result

This work was limited to Rig 2 RTX 4090 canaries. The commercial site, prices,
Founder Pack, billing, catalog authorization, user balances and save data were
not changed.

The following material records the archived 2026-12-07 1080p baseline.
External browser streaming was qualified at 1920x1080 through direct UDP.
The browser decoded 2,187 H.264 frames with zero packet loss and zero dropped
frames at the sampling point. The official Steam/Rockstar EULA was visible and
interactive; legal acceptance was intentionally left to the user.

Native 2560x1440 was not yet qualified at that baseline. The 2026-12-08 update
above supersedes that limitation for the isolated canary.

## Archived deployed state at the 2026-12-07 baseline

| Item | Value |
|---|---|
| Active customer release | `/opt/cloudgaming-windows-all-20261207T1825Z` |
| Active symlink | `/opt/cloudgaming-windows-all-current` |
| Recorded rollback pointer | `/var/lib/pcg-windows-catalog/streaming-release-rollback` |
| Stable slots | Rig 2 `warm01` RTX 4090 and `warmc2` RTX 4090 |
| Stable display | Titan Virtual Display Studio, 1920x1080@60 |
| VDD experiment | signed VDD 26.12.3.103, native 2560x1440@60, not active |

The latest VDD-capable code and tests are on branch
`streaming-performance-20261207`; they are staged as a canary and are not
promoted to the fleet.

## External EULA streaming evidence

Session: `6a16fbec-48c7-4748-bbe4-d7282b847194`

Conditions: Rig 2 RTX 4090, returning approved profile, browser on the external
Hostinger IPv4 endpoint, direct UDP, no TURN relay selected.

| Metric | Before | After |
|---|---:|---:|
| SDP answer accepted | yes | yes |
| Peer `connectionState` | connected | connected |
| Selected candidate pair | UDP host/prflx | UDP host/prflx |
| Browser decoded frame | intermittently reported | 2,187 |
| First visible EULA frame | not captured | 181.342 s after player navigation |
| Frame size | 1920x1080 | 1920x1080 |
| `video.readyState` | 0 in the stopped sample | 4 |
| `video.paused` | true after stop | false |
| Packets lost at sample | 0 | 0 |
| Frames dropped at sample | 688 in the earlier aborted run | 0 |
| WebRTC RTT at sample | not stable | 23 ms |
| Input channels | closed after stop | both `open` |
| Legal EULA auto-accepted | no | no |

The first ten seconds after the first decoded frame increased from 55 to
1,511-1,797 decoded frames, approximately 56-58 decoded FPS including
measurement boundaries. The EULA is a static WGC image; capture stopped
incrementing frames after the screen settled while browser playback time kept
advancing. This is not a substitute for a 60-second gameplay pacing test.

Evidence:
`docs/evidence/cloudgaming-steam-eula-20261207.png`

SHA-256:
`6decd203e7c1e7c83216dda70699f9635f0726719f5295b4109bcaffe56d7320`

The screenshot shows the official Steam EULA, Rockstar legal link, visible
pointer, `Acceptă` and `Anulează`. No accept action was sent.

## Measured startup

These are platform measurements, not first gameplay frame.

| Path | Value | Conditions |
|---|---:|---|
| Warm lease before EULA | 88.82 s | RTX 4090, returning approved profile |
| Auth window selected | 30.4 s after sender route | Steam EULA generation |
| Sender dispatched | 5.6 s | WGC/NVENC/Direct WebRTC |
| Answer accepted | 26.8 s after sender dispatch | external direct UDP |
| Browser connected | 0.57 s after local answer | browser ICE stats |
| First visible streamed frame | 181.342 s after navigation | wall-clock browser measurement |
| Manual EULA login/accept time | not included | intentionally pending |

## What caused the original failure

The earlier report stopped at SDP answer acceptance and assumed that
`connected=false` meant the media path was dead. Network capture and browser
stats proved otherwise:

- sender offered 12 host and 3 server-reflexive candidates;
- the browser gathered host and server-reflexive UDP candidates;
- both directions exchanged ICE traffic on the selected UDP pair;
- DTLS/SRTP completed;
- Chromium decoded H.264 video.

The SCTP error seen at the end of an early run occurred when the QA browser
closed the session, not as proof that the transport never connected. The
remaining web UI failure was a player/decode handoff problem, not NAT.

## Virtual display 26.12.3

Official source:
`VirtualDrivers/Virtual-Display-Driver`, tag `26.12.3`.

| Check | Result |
|---|---|
| Archive SHA-256 | `9238068c6288e05445381e7bfb111d71e1a554d44f5f9293d5156d181c83c066` |
| License | MIT |
| Authenticode | valid, SignPath Foundation |
| Installed driver version | 26.12.3.103 |
| Native mode | 2560x1440@60 |
| D3D12 swap chain | disabled after instability |
| Active sessions with VDD | not deployed |

The installer now uses the Unicode SetupAPI entry points, corrects the
multi-string hardware ID, recognizes the signed driver, disables the supplied
D3D12 swap chain, removes the active Titan device while retaining its package,
and selects 1440p in the interactive seat.

Observed blocker:

- fast user switching with the active IDD leaves Winlogon/LogonUI without a
  queryable user token or blocks QGA;
- boot-time portable-profile login reaches LogonUI but the target profile does
  not take the console.

Production therefore remains on Titan until this Windows session-transition
interaction is fixed and a native 1440p browser frame is demonstrated.

## Rollback

The recorded rollback pointer is:

```text
/var/lib/pcg-windows-catalog/streaming-release-rollback
```

To force the known stable release:

```bash
sudo ln -sfn /opt/cloudgaming-windows-all-20261207T1825Z \
  /opt/cloudgaming-windows-all-current
sudo systemctl restart pcg-v2-windows-catalog@warm01.service
```

To remove only the VDD device/package from an experimental guest:

```bash
sudo python3 scripts/windows-vdd-canary.py /path/to/agent.sock remove
```

Titan remains in the golden image and can be restored through
`windows_display.prepare_display`.

## Remaining blockers

1. The legal Steam EULA remains pending for the user's personal profile.
2. GTA gameplay and its first in-game frame are not yet qualified.
3. A full two-customer A→B→A profile and save-isolation qualification remains.
4. A fresh accepted Pearl share was still pending at the final canary check;
   the miner process was running at 100% GPU utilization.
5. HEVC/AV1 negotiation, gameplay frame pacing and real input-to-display
   latency remain unmeasured.
6. The 20–30 second warm-preparation target is not met; current guarded
   preparation is `44.26–47.57 s`.
7. No fleet rollout is authorized from this canary result.

## Personal test

1. Open `https://cloudgaming.ro`, sign in and open GTA V Enhanced.
2. Start the isolated Rig 2 RTX 4090 canary. The stable production fallback
   remains 1920x1080.
3. Accept the official EULA personally in the streamed window.
4. Do not send the password, Steam Guard code or profile files. Record only the
   session ID and the QA telemetry shown by the authenticated player.

