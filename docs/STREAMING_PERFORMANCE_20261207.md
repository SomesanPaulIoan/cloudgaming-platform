# CloudGaming.ro streaming performance — 2026-12-07

## Scope and result

This work was limited to the Rig 2 RTX 4090 canary
`GPU-1ec8e934-9f53-ad06-d20c-20b151963b46` (`0000:01:00.0`). The commercial
site, prices, Founder Pack, billing, catalog authorization and save balances
were not changed.

GTA V Enhanced now reaches the official Steam EULA window through the browser
authentication path. Gameplay, 1440p capture, input-to-display latency and
frame pacing are **not qualified yet**. Do not promote the canary to the fleet.

## Deployed canary

| Item | Value |
|---|---|
| Release | `/opt/cloudgaming-windows-all-20261207T1825Z` |
| Release SHA-256 | `ee0aed6f6e887ca11d7ff168277f65866a57a9d51efc370a28651514f92bc8e4` |
| Active symlink | `/opt/cloudgaming-windows-all-current` |
| Rollback | `/opt/cloudgaming-windows-all-20261207T1414Z` |
| Git tag | `streaming-performance-20261207-canary` |

## Measured GTA startup

These are platform measurements, not request-to-gameplay measurements.

| Path | Measured value | Conditions |
|---|---:|---|
| Warm lease after disk/prerequisite fixes | 49.13–55.76 s | Rig 2, RTX 4090, returning profile |
| GTA internal preparation | 24.41–68.93 s | Included in warm lease above |
| Steam EULA window selected | 28.9–29.8 s after sender route | Browser auth generation |
| First WebRTC answer accepted | 28.6–29.1 s after sender dispatch | Direct or relay request |
| First gameplay frame | not reached | Steam EULA/WebRTC connection blocker |
| Login time | included manual/official Steam UI | not separated yet |

Representative final warm lease:

```json
{"network":0.01,"library":0.02,"profile":6.98,"console":12.47,
 "steam-selection":2.35,"guest":30.28,"total":52.12}
```

Representative GTA lease:

```json
{"capture-scripts":0.00,"tasks":10.79,"library":8.98,
 "prerequisites":0.00,"vault-restore":5.41,"steam":5.09}
```

## Verified fixes

- Warm GTA disks are brought online before NTFS enumeration.
- GTA uses a disposable writable QCOW2 overlay over the immutable approved
  library. This preserves the base image while allowing Windows to mount NTFS.
- The approved volume can have an empty NTFS label; identity is still enforced
  by QEMU serial, manifest, executable signature and SHA-256.
- First-launch GTA capture manifests are initialized safely.
- Rockstar Launcher uses `/s /f`, and Social Club entries are completed with
  signature verification.
- Steam `steamwebhelper.exe` is included in the capture manifest when present.
- Windows console selection verifies the current WTS session owned by the
  limited seat instead of trusting a stale active-console ID.
- Steam EULA CEF windows with empty or `Steam` titles are recognized only after
  the signed Steam process and its `ShowEula` log action are verified.
- Persistent display and prerequisite work is reused during warm bootstrap.
- GTA supports bounded `PCG_GTA_*` media overrides for 1080p and 1440p.

## Streaming measurements available in this session

| Metric | Result |
|---|---|
| Codec | H.264 (production pipeline) |
| Direct ICE candidates | `host=12`, `srflx=3` |
| Answer accepted | yes |
| Sender connected | no |
| First decoded frame | not reached |
| Decoded FPS / capture FPS | not measured |
| Frame pacing P50/P95/P99 | not measured |
| RTT / jitter / packet loss | not measured |
| Input-to-display | not measured |

Historical LAN reference, not comparable to today's failed external path:

| Metric | Historical value |
|---|---:|
| Capture/encode FPS | 60.00 |
| Decoded FPS | 59.98 |
| Estimated presentation FPS | 56.29 |
| Freezes | 0 over 635.6 s |
| Estimated input reaction P50 | 105.0 ms |
| Estimated input reaction P95 | 112.3 ms |

The historical values used a different VM snapshot, transport conditions and
measurement method. They are not an AFTER result for today's canary.

## Virtual display 26.12.3

Official release:
`VirtualDrivers/Virtual-Display-Driver` tag `26.12.3`.

- Archive SHA-256:
  `9238068c6288e05445381e7bfb111d71e1a554d44f5f9293d5156d181c83c066`
- License: MIT.
- Package declares IddCx `0102`; 1.11 capability must be checked on the
  installed Windows runtime rather than inferred from the release notes.
- Settings include 1920x1080@60, 2560x1440@60 and higher refresh modes.
- D3D12 swap chain and hardware cursor are enabled in the supplied settings.
- The driver is **not installed** on the production canary.
- Titan Virtual Display remains the rollback and active display.

The reviewed installer and canary inspection tool are
`scripts/windows-vdd-canary.py`. Installation must first run on the isolated
Rig 2 canary and verify Authenticode, device enumeration, 1440p output, GTA
render resolution, WGC dimensions and NVENC dimensions.

## Rollback

Current production streaming source before this work:

```text
/opt/cloudgaming-windows-all-20261207T1414Z
```

The recorded rollback pointer is:

```text
/var/lib/pcg-windows-catalog/streaming-release-rollback
```

To roll back the code-only canary:

```bash
sudo ln -sfn /opt/cloudgaming-windows-all-20261207T1414Z \
  /opt/cloudgaming-windows-all-current
sudo systemctl restart pcg-v2-windows-catalog@warm01.service
```

Keep the Titan Virtual Display driver installed. If a VDD canary is later
installed, remove only the VDD device/package from the host:

```bash
sudo python3 scripts/windows-vdd-canary.py /path/to/agent.sock remove
```

Re-enable the Titan helper in the guest:

```powershell
Enable-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'PersistentVirtualDisplay'
```

## Remaining blockers

1. The Steam EULA must be accepted once in the persistent test profile.
2. The auth WebRTC generation produces a valid offer and receives an answer,
   but the sender never reports a connected media path on this external test.
3. 1440p cannot be qualified until VDD 26.12.3 is installed and the complete
   display-to-browser pipeline reports native 2560x1440.
4. No GTA gameplay frame was produced, so FPS, frame pacing, input/audio and
   idle-to-Pearl recovery remain unmeasured for this canary.

## Personal test

1. Open `https://cloudgaming.ro`, sign in, select GTA V Enhanced and the Rig 2
   RTX 4090 canary.
2. Start the session and accept the official Steam EULA in the streamed window.
3. If direct UDP does not connect, allow the player to fall back to TURN; do not
   force relay when direct succeeds.
4. Report the session ID shown by the player. Do not send passwords, Steam
   Guard codes or personal profile files.
5. The session data needed for diagnosis is exported by the authenticated QA
   player/API: resolution, codec, FPS, bitrate, RTT, jitter, loss, decode time,
   dropped frames, frame pacing and estimated latency.

