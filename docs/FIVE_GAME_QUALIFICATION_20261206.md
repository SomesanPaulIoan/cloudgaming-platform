# Five-game qualification — 2026-12-06

## Dota 2 (AppID 570)

Status on Rig 2 `warmc2`: gameplay-qualified; not yet qualified on the other
rigs.

- Build `27160998`, 8,682 files, executable SHA-256
  `185d1b698e8b9a41b4c374a54ca485d469d695bce7968916d1d9d76f7daa8cfd`.
- Steam session `83ea51bc-0eda-41f8-af95-4c24cf4a0dbe` launched through the
  signed Steam client. `dota2.exe` was observed in the limited `pcg-client`
  console, never as SYSTEM or an administrator.
- A real 5v5 match was entered. The approved process remained
  `G:\SteamLibrary\steamapps\common\dota 2 beta\game\bin\win64\dota2.exe`.
- External WebRTC qualification decoded 285–302 gameplay frames at
  1920×1080 after the match started. The final telemetry sample reported
  18,399 decoded frames, 420 dropped frames, zero lost packets, and a
  UDP candidate pair with 24 ms RTT.
- Video cadence over the last five seconds was approximately 58.5 FPS.
- Audio arrived through Opus: 2,670,506 bytes and 16,586 packets in the final
  sample, with 2 ms jitter and zero packet loss. The sample includes 22
  freezes totaling 8.451 seconds across the full stream.
- Left-click navigation and a right-click movement command changed the hero
  position in the live match. These were injected only into the verified
  `dota2.exe` window owned by the limited customer seat.
- The legacy browser pointer-lock UI still displayed “Browserul nu a putut
  captura mouse-ul” in headless Chrome. Direct QAPilot injection proved the
  Windows input path; physical browser pointer-lock remains a client-QA item.
- Cleanup completed in 42.47 seconds (`guest=13.56s`, `library=25.88s`,
  `profile=2.56s`, `network=0.46s`). Pearl revision 5 returned
  `MINER_SHARE_ACCEPTED` after the session reached `COMPLETED`.
- Remaining Dota gates before fleet READY: repeat the same live test on Rig 1,
  Rig 3 and Rig 4; exercise physical Chromium pointer lock; validate a
  supported controller path or record that Dota has no required controller
  acceptance; repeat the A→B→A persistence check with a second account.

Evidence:

- `docs/evidence/dota2-rig2-match-20261206.png`
- `docs/evidence/dota2-rig2-input-move-20261206.png`

## Steam UAC root cause

Steam emits the elevation request from its common redistributables app
(`AppID 228980`), not from the game executable:

```text
"P:\Profile\Steam\bin\SteamService.exe" /installscript \
"P:\Profile\Steam\steamapps\common\Steamworks Shared\runasadmin.vdf" 570
```

The missing machine-wide completion data was:

- VC++ 2010 x86/x64 under
  `HKLM\Software\Valve\Steam\Apps\CommonRedist\vcredist\2010`.
- VC++ 2022 x86/x64 version `14.51.36247.0` under the corresponding `2022`
  key.
- DirectX Jun2010 `dxsetup`.

`Prepare-SteamCommonRedist.ps1` now installs the signed Microsoft VC++ 2010,
2015–2022 and DirectX packages as SYSTEM, writes the Steam completion keys in
both registry views, and verifies the actual runtime DLLs. It runs before
Steam starts in every standard catalog lease. UAC remains enabled and the
customer account remains outside Administrators.

PUBG and War Thunder additionally use the publisher-supplied BattlEye
launchers. `Prepare-GameAntiCheat.ps1` invokes the signed official installer
as SYSTEM after the verified game library is mounted, then validates the
system-wide `BEService`. No anti-cheat mechanism is modified or bypassed.

Warframe has a separate elevation trigger in
`Warframe\Tools\Launcher.exe`: the signed launcher creates eight Windows
Firewall rules on its first run. Running that official launcher as SYSTEM
created the reviewed rules without a customer prompt. The expected rules are
eight `Warframe Steam ...` TCP/UDP, inbound/outbound entries.
`Prepare-GameFirewall.ps1` now performs and validates this provisioning before
the limited session, while `Launcher.exe` is also pinned as an approved auth
surface so update/EULA/PLAY remains visible to the customer.

## Remaining catalog qualification

Overwatch 2, PUBG, War Thunder and Warframe are installed and their manifests,
payloads and executable hashes are verified. They are not READY until the same
real gameplay, input, media, cleanup and mining-recovery gates pass.

## Browser authentication contract

The customer-facing browser keeps the official publisher window visible during
the `auth` phase. Pointer, keyboard, clicks and the publisher's MFA prompts
travel through the same authenticated CloudGaming DataChannel already used for
gameplay. The browser server never receives or stores the account password.
The selected profile volume owns any publisher token or refresh cookie that the
application itself retains.

For Overwatch, the approved `Overwatch.exe` window is included in the auth
surface; for Warframe, the signed launcher and the approved `Warframe.x64.exe`
login window are included. The authentication grace period is ten minutes so
an MFA response is not treated as a launch failure. The final session is still
not READY until a real gameplay frame, input, media, cleanup and mining
recovery are observed.

The public catalogue is fail-closed. `catalog_titles` records
`INSTALLED`, `AUTHENTICATION_REQUIRED`, `TESTING`, `READY` and `INCOMPATIBLE`;
the landing page renders only rows that are both `READY` and commercially
authorized. Free-to-play status is carried separately and displayed in the
authenticated library and landing card.

### Warframe observed blocker

The no-UAC path was verified end to end through the signed Warframe launcher:
the eight firewall rules existed before the customer start, EULA was no
longer requested, the launcher showed `WARFRAME IS UP TO DATE!`, and PLAY
started `Warframe.x64.exe` in the limited customer session.

The first PLAY pass ran the launcher's silent content update. A second PLAY
then launched the real client, but the updater had changed
`Warframe.x64.exe` inside the session overlay:

- approved canonical hash:
  `728d0f44c80aca3d43262a84223168f389bc7ca9e5c5c9abbc5f8bcdfad126ad`
- updated overlay hash:
  `dae100202115919c89440c9ef320f691113ee8dcaf01205cbd180072c35aabdb`

The process observer correctly rejected the changed executable. This is not a
launch-governance bug; it means the canonical Warframe install is not actually
up to date. The next build must run Warframe's signed updater against the
download VM, wait for completion, commit that game overlay into the canonical
image, replace the build/executable metadata, and redistribute the corrected
library. Warframe remains blocked until then.

### Warframe follow-up

The signed updater was completed in the download VM and its small overlay was
published as a QCOW2 delta backed by the combined library. The approved
executable is now
`dae100202115919c89440c9ef320f691113ee8dcaf01205cbd180072c35aabdb`;
the manifest SHA-256 is
`5475d7ca908dc731f3705bfecff87d48a64a48b69518ebcf32ca6d8b3eaf1829`.
The executable is Authenticode-valid and signed by Digital Extremes Ltd.

On Rig 2, the signed launcher reported `WARFRAME IS UP TO DATE!`, PLAY started
the approved 64-bit client in the limited `pcg-client` session, and external
WebRTC reached the real Warframe login screen. The remaining blocker is
account authentication: `LOGIN WITH STEAM` returned
`Login failed. Invalid email address format`, and no authenticated Warframe
profile is present. The client was stopped, cleanup measured 46.15 seconds, and
Pearl returned `MINER_SHARE_ACCEPTED`. Warframe is not READY because no
gameplay session was reached.

## Overwatch 2 root cause and current gate

The previous “no window” symptom had two independent causes:

1. The per-session host firewall allowed only TCP 80/443/27015–27050. A
   Blizzard login connection to `35.234.166.48:1119` remained `SynSent`,
   although the same connection succeeded from the host. Windows warm egress
   now explicitly permits the reviewed Blizzard authentication ports TCP
   1119, 3724 and 6113 while retaining default-deny and the LAN/Tailscale/host
   denial rules.
2. Windows generated an interactive app-wide inbound firewall prompt for the
   signed `Overwatch.exe`. `Prepare-GameFirewall.ps1` now validates the
   Blizzard Authenticode signer and provisions program-scoped inbound rules
   for TCP 1119/3724/6113 and UDP
   3478-3479/5060/5062/6250/12000-64000, plus outbound rules. It replaces only
   prompt-generated `Query User` block rules for that exact executable. UAC is
   unchanged and the customer remains non-administrative.

After both fixes, Overwatch started in the limited session, established TCP
connections to Blizzard on port 1119, and reached the Battle.net QR login
screen with the Steam persona `PAUL.SOMESAN02`. No firewall or UAC prompt
appeared. The remaining blocker is that the Steam account is not associated
with a usable Battle.net account. The client reached `PREPARING_STREAM` but no
gameplay frame was produced because authentication cannot proceed. Cleanup
after stopping the HTTP session took 21.81 seconds. Overwatch is not READY.

Evidence:

- `docs/evidence/overwatch2-battlenet-login-20261206.jpg`

## PUBG and War Thunder current blockers

PUBG reached Steam's `RunningInstallScript` stage. Windows created
`consent.exe` while the limited user requested the BattlEye installation
path. The publisher-signed `BEService` was installed system-wide as
LocalSystem, but it was stopped with Win32 exit code `1077`
(`ERROR_SERVICE_NEVER_STARTED`). No `TslGame.exe` was observed in the
customer session, so no gameplay result exists.

`Prepare-GameAntiCheat.ps1` now starts the reviewed `BEService` as SYSTEM and
waits for `Running` before Steam is launched. This does not modify, disable
or bypass BattlEye. A fresh PUBG launch with this provisioning is the next
required gate.

The first War Thunder request expired as `Workerul nu a preluat solicitarea`
while a new persistent Windows profile was being synchronized. It did not
reach the anti-cheat launcher, so it is not a KVM or BattlEye result yet.

### War Thunder final launch attempt

After moving the official `BEService` start into the pre-launch path, a real
Steam launch on Rig 3 reached the following processes in limited session 3:

- `beac_wt_mlauncher.exe`
- `aces_BE.exe`
- system-session `BEService.exe`, running as LocalSystem

The signed payload `G:\SteamLibrary\steamapps\common\War Thunder\win64\aces.exe`
existed, was 133,170,768 bytes and had a valid Authenticode signature from
GAIJIN NETWORK LTD. BattlEye never started it. No `aces.exe`, game window or
gameplay frame appeared after more than two minutes, and the stream remained
on an auth window. No anti-cheat control was modified or bypassed.

The session was stopped. Cleanup completed in 43.29 seconds; no READY state
was assigned. A subsequent retry must first explain the stalled transition
from the signed `aces_BE.exe` wrapper to `aces.exe`, without disabling the
hypervisor or weakening BattlEye.
