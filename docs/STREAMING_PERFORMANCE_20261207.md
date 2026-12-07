# CloudGaming.ro streaming performance — 2026-12-07

## Scope and result

This work was limited to Rig 2 RTX 4090 canaries. The commercial site, prices,
Founder Pack, billing, catalog authorization, user balances and save data were
not changed.

External browser streaming is now qualified at 1920x1080 through direct UDP.
The browser decoded 2,187 H.264 frames with zero packet loss and zero dropped
frames at the sampling point. The official Steam/Rockstar EULA was visible and
interactive; legal acceptance was intentionally left to the user.

Native 2560x1440 is implemented and enumerated on an isolated VDD canary, but
the full 1440p pipeline is **not qualified**. Windows does not switch to the
portable customer profile reliably while the IDD is active. The stable primary
slot was rolled back to Titan Virtual Display for tonight's customer session.
No upscaling is presented as 1440p.

## Deployed state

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
3. VDD 26.12.3 reaches native 1440p in an idle canary but cannot be combined
   with the current Windows profile-switch flow safely.
4. HEVC/AV1 negotiation, gameplay frame pacing and real input-to-display
   latency remain unmeasured.

## Personal test

1. Open `https://cloudgaming.ro`, sign in and open GTA V Enhanced.
2. Start a Rig 2 RTX 4090 session. The stable customer path is 1920x1080 until
   the 1440p blocker is closed.
3. Accept the official EULA personally in the streamed window.
4. Do not send the password, Steam Guard code or profile files. Record only the
   session ID and the QA telemetry shown by the authenticated player.

