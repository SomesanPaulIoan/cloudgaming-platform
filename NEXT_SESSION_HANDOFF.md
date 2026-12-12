# CloudGaming.ro — Session Handoff

## Update `2026-12-12 22:05 UTC` — paused for the day; mining restored on all 5 GPUs

The owner paused GTA work for the day and asked for mining to be restored on
every GPU. The host was rebooted a second time to recover the GPUs that had
fallen off the bus after the VFIO churn; all five RTX 4090 are visible again.
The five host miner containers (`pearl-gpu-01/81/82/c1/c2`) were restarted and
are at 100% GPU utilization. The warm workers are provisioning back to their
idle/mining state on release `20261212T1855Z`.

Final code changes today (all committed):

- Legacy Steam EULA surfacing (`9c50b13`, `96c45a1`, `fa47654`).
- Legacy Rockstar SDK depot pin so Steam skips `RunningInstallScript`
  (`3c2c729`, `480f1f9`).
- Defender path exclusions applied robustly during provisioning (`14b4c9b`,
  `d008e2b`).
- Reduced Windows host reserve from `total//8` to `total//10` so warm slots
  admit with the extra standalone golden (`75b60e3`).
- New standalone golden
  `windows-win11pro-26300.9457-defender-standalone-20261212.qcow2` with
  Tamper Protection off + DisableAntiSpyware in the SOFTWARE hive (SHA256
  `848afbeccce6227a77a92a45ef40c290635e1e256eb78fa33eb7539e4e12f451`); all
  configs point at it. Original golden kept for rollback.

Tomorrow's first step: once the warm slots report `ready for leases` and the
post-boot Defender scan has settled (load < 2, QGA responsive), start one GTA
V Legacy session and watch whether Steam skips `RunningInstallScript` and
reaches `PlayGTAV.exe` -> Rockstar Launcher. The browser input DataChannel
re-arm after the auth-window switch is the known secondary issue.

## Update `2026-12-12 16:25 UTC` — GPUs need a host reboot; golden Defender fix prepared

Created `windows-win11pro-26300.9457-defender-standalone-20261212.qcow2`
(standalone, SHA256 `848afbeccce6227a77a92a45ef40c290635e1e256eb78fa33eb7539e4e12f451`)
with Tamper Protection off and `DisableAntiSpyware`/`DisableRealtimeMonitoring`
set in the SOFTWARE hive, so Windows Defender no longer churns CPU in the warm
VMs. All Rig 2 configs now point at this golden (backup of the original is
`windows-win11pro-26300.9457-242c709b.qcow2.bak-predefender`).

During GPU recovery the host NVIDIA GPUs were unbound from vfio-pci and the
nvidia driver could not re-bind them ("No such device" / NVRM probe failed).
All five GPUs are now unbound and `nvidia-smi` reports no GPUs. A **host
reboot is required** to re-enumerate the GPUs. The catalog workers are
enabled and will auto-start; the control plane is started manually via
`private-cloud-gaming/launch-browser.sh` and must be restarted after reboot.

After reboot: wait for the warm slots to reach `ready for leases`, then start
one GTA V Legacy session and verify the SDK pin (Steam skips
`RunningInstallScript`, PlayGTAV.exe appears).

## Update `2026-12-12 15:20 UTC` — Defender CPU churn and QGA guest-exec failure

The Legacy SDK depot pin and Defender exclusions are deployed (`1500Z`). The
end-to-end test is blocked by two operational issues, not by game-launch code:

1. Windows Defender real-time scanning is still active in the freshly booted
   VMs (`RealTimeProtectionEnabled=True`, MsMpEng ~150s CPU). The
   `Disable-QASecurity.ps1` `DisableAntiSpyware` policy is ignored because
   Tamper Protection is on. The added `ExclusionPath` entries (G:, P:,
   CloudGaming, Steam) do not stop the C: overlay scan. Fix by baking a
   Defender/Tamper-Protection disable into the golden image (or disabling
   Tamper Protection in-session via HKLM Features\TamperProtection + reboot).

2. QGA `guest-exec` now returns "Failed to execute helper program (Permission
   denied)" on every warm slot, so both the operator scripts and the worker
   setup steps (library transition, redistributables) stall/time out. This
   started after the Defender scans; likely the guest-agent helper path is
   being locked. A clean VM reboot and a settled idle window are required.

Sessions kept failing at `BOOTING_VM`/library-transition with QGA timeouts, or
at worker crash on a shared profile lock (`qemu-img info` on
`profiles/portable/1/profile.qcow2`) when a fresh session raced a previous
session's cleanup. Orphaned catalog QEMUs were SIGKILLed and workers restarted.
warm82 is down with a VFIO rebind failure on `82:00.0` (GPU unbound).

Next: reboot the idle VMs once, wait for load to settle, then run one Legacy
session. Verify the SDK pin (Steam skips RunningInstallScript, PlayGTAV.exe
appears) before touching anything else.

## Update `2026-12-12 14:05 UTC` — fleet restarted; profile-attach race noted

After deploying the Legacy SDK depot pin (`20261212T1340Z`) two transient
failures appeared under repeated retries: a `CustomerConsole` observe timeout
on a busy VM, and a worker crash on `qemu-img info` for
`profiles/portable/1/profile.qcow2` when a fresh session raced the previous
failed session's cleanup (the shared account profile is not serialized across
slots). The profile image itself is healthy. All five Rig 2 workers were
restarted cleanly; wait for `ready for leases` before starting the next GTA
session and avoid back-to-back retries within the cleanup window.

## Update `2026-12-12 13:40 UTC` — Legacy SDK depot pin (fixes RunningInstallScript)

The earlier Legacy installscript patch alone was insufficient: Steam's
`DownloadingDepots` re-downloaded the SDK depot 1899671 and overwrote the
qualified `installscript_sdk.vdf` during `-applaunch`, leaving Steam stuck in
`RunningInstallScript` -> `Launcher.exe -reinstall_sc` again.

Fix (commit `480f1f9`, release `20261212T1340Z`): `revert_gta_sdk_manifest()`
now also pins depot 1899671 in `appmanifest_271590.acf` to the qualified
manifest `1485889209049850950` / size `283148848` (the same pin the Enhanced
sealed acf uses) and zeroes `BytesToDownload/BytesToStage/BytesStaged`. With
the depot pinned, Steam downloads the qualified `installscript_sdk.vdf`
(Social Club 2.4.0.302 + Launcher 101103150) that matches the HasRunKeys
already present in the registry, so `RunningInstallScript` is skipped.

Rig 1/3/4 maintenance windows were re-pinned to keep GTA sessions on Rig 2.

## Update `2026-12-11 22:08 UTC` — Legacy Rockstar SDK pin (the actual Legacy blocker)

The Legacy launch after EULA was stuck at Steam `RunningInstallScript` with
`Launcher.exe -skipPatcherCheck -upgrade -reinstall_sc` (session 0) and the
Rockstar service `Access is denied` loop. Root cause found: the Legacy
`installscript_sdk.vdf` still declares Social Club `2.4.0.319` + Launcher
`101113202`, while the qualified build on C: is Social Club `2.4.0.302` +
Launcher `101103150` (the Enhanced pin). The registry HasRunKeys are already
`2.4.0.302=1` / `101103150=1`, so Steam saw a mismatch and re-ran the Social
Club installer, which then failed with `Access is denied`.

Fix (commit `3c2c729`, release `20261211T2205Z`): `revert_gta_sdk_manifest()`
now also covers AppID 271590 and writes a qualified Legacy install script
(`gta-legacy-271590-installscript-sdk.vdf`, same 2.4.0.302/101103150) into
`Grand Theft Auto V\installscript_sdk.vdf`. `_StandardCustomerLease.prepare`
invokes it after the standard library mount, before Steam starts.

This should let Steam skip `RunningInstallScript` and proceed to
`PlayGTAV.exe` -> Rockstar Launcher. The browser input DataChannel re-arm
after the auth-window switch still needs a separate fix for in-browser dialog
acceptance.

## Update `2026-12-11 21:50 UTC` — Legacy EULA fixed end-to-end; Rockstar denial confirmed for Legacy too

Legacy now reaches the Steam EULA and streams it to the browser. The owner
accepted it in a live session on warm82 (`26081846`). The remaining chain:

- Steam login (auto-login persists after the owner ticked "Remember password").
- `-applaunch 271590` -> `ShowEula` -> the agreement window is now captured
  (generation 3) instead of timing out at `WAITING_FOR_STEAM_LAUNCH`.
- After EULA acceptance the launch reaches the Rockstar Launcher, but
  `RockstarService.exe` (LocalSystem) still loops `Last error: 5 (Access is
  denied)` every 10 s, exactly as on Enhanced. `Launcher.exe` runs in session 0
  with `-skipPatcherCheck -upgrade -reinstall_sc` (the pre-warm self-upgrade
  from `Prepare-GtaPrerequisites.ps1`) and no SocialClubHelper/GTA5 ever
  appears. This confirms the Rockstar service denial blocks Legacy too.

Evidence that the regression is the Windows golden, not Rockstar/Steam/NVIDIA:
the old golden `windows-client-26100.qcow2` (Enterprise 26100, pre-Pro) has
byte-identical `Launcher.exe` (30977144), `RockstarService.exe` (1695352),
`SocialClubHelper.exe` (2535032) and the same NVIDIA driver `32.0.16.2140`.
The only material delta is Windows 26100 Enterprise -> 26300 Pro.

Next: boot `windows-client-26100.qcow2` on a spare Rig 2 slot and run the
Rockstar Launcher upgrade once to check whether the service denial disappears.
If it does, re-qualify/restore that snapshot (owner already requested the old
snapshot) and re-apply only the Legacy EULA fixes on top.

Also noted: the browser input DataChannel does not re-arm after the auth
window switch (login -> EULA) in the QA Chrome (`inputReady=false`,
`phase=null`); `scripts/accept-customer-eula.py` returns
`CUSTOMER_EULA_NOT_FOUND` while the Steam EULA is up. The owner was still able
to accept manually, so the block is secondary to the Rockstar denial.

## Update `2026-12-11 22:05 UTC` — old-golden test: "Access is denied" is pre-existing, not the Pro regression

Booted the pre-Pro golden `windows-client-26100.qcow2` (Enterprise 26100) on
warmc2 with release `20261205T104500Z`. Its `service_log.txt` already contains
the identical `Connected from N` -> `Last error: 5 (Access is denied)` loop
dated 2026-11-30 10:10, from the original image build. The Rockstar service is
currently Stopped on that image. Conclusion: the Rockstar service denial is
NOT caused by the Windows 11 Pro 26300 migration and is probably harmless
background retry noise; the handoff's earlier "anti-VM" attribution is wrong.

This means the immediate Legacy blocker is the browser input DataChannel not
re-arming after the auth-window switch (login -> EULA), not the Rockstar
service. The owner could not click "I Agree" in generation 3. Next session
work should trace the generation-3 `cg-pilot-motion`/`cg-pilot-control`
DataChannel negotiation (proof + input-ready) before re-testing the Rockstar
handoff.

## Update `2026-12-11 19:35 UTC` — Legacy Steam EULA surfaced; both canary slots on 1931Z

The owner switched to GTA V Legacy (AppID 271590) on warmc1. That session
timed out at `WAITING_FOR_STEAM_LAUNCH` because Steam was blocked on
`LaunchApp waiting for user response to ShowEula` and the observer never
selected the agreement window: the agreement path in
`Get-CustomerStreamWindow.ps1` was hardcoded to AppID 3240220.

Fix (commit `9c50b13`, release `20261211T1931Z`):

- `Test-CustomerSteamAgreement`, `Test-SteamAgreementImage` and
  `Test-CustomerSteamAgreementWindow` now take the AppId; the EULA/OCR title
  check accepts both `Grand Theft Auto V` (Legacy) and
  `Grand Theft Auto V Enhanced`.
- The auth agreement condition now matches `271590` as well as `3240220`, so
  the Steam EULA window is captured and the owner can accept it in-browser.
- `WindowsSender.launch_authenticated_game` for non-Enhanced titles returns
  `ALREADY_LAUNCHING` when the Steam console is waiting on ShowEula, so the
  worker stops re-dispatching `-applaunch` over the visible EULA dialog.

warmc1 and warmc2 canary drop-ins now both point at
`/opt/cloudgaming-windows-all-20261211T1931Z`. The other Rig 2 slots remain on
`20261211T1740Z`.

The shared Rockstar blocker is unchanged: `RockstarService.exe`
(LocalSystem, Launcher 1.0.110.3150) still logs `Last error: 5 (Access is
denied)` every 10 s after the Launcher client connects, and the Launcher
stalls on `Connecting to Rockstar Games Services`. This affects both Enhanced
and Legacy because both use the machine-wide Rockstar Games Launcher. Next:
capture the Launcher client-side log during a live session and test the
pre-Pro golden `windows-client-26100.qcow2` to rule in/out the Windows 11 Pro
26300 migration as the regression.

## Update `2026-12-11 19:20 UTC` — Rockstar Library Service error solved; online check stalls

Release `20261211T1900Z` (commit `b766c49`) pins GTA Enhanced to the
qualified Rockstar SDK by re-seeding the sealed app manifest with the current
1899671 depot manifest id and zeroed pending bytes, while keeping the
previously-qualified Launcher (101103150 = 1.0.110.3150) and Social Club
(2.4.0.302) files. Combined with native Steam, the "Failed to connect to the
Rockstar Games Library Service" error is GONE: the content preflight now
returns `GTA_CONTENT_READY:4:0/0` (no depot download) and the Launcher
reaches "Connecting to Rockstar Games Services".

The Launcher then stalls on that online check. `RockstarService.exe` still
logs `Last error: 5 (Access is denied)` every 10 s with no backend TCP
connection; the customer Launcher likewise has no outbound connection. The
old SDK, native Steam, matching versions, reachable Rockstar CDN and clean
ProcMon file/registry traces all point to a local (token/impersonation or
anti-VM) denial. Rockstar officially does not support virtualized
environments. Next: obtain a known-good snapshot or raise a Rockstar support
case with the exact `Access is denied` service log.

## Update `2026-12-11 18:40 UTC` — native Steam works; Rockstar service denial is independent

Native (machine-wide) Steam mode is now implemented and canary-verified on
warmc2 (`native_steam=true`, release `20261211T1830Z`, commits `88169c1`):
the portable Steam client's "Failed to create Service pipe (GLE 2) /
Failed to connect to Steam Service (GLE 183)" is gone. The warm seat skips
`set_portable_steam`, and provisioning bootstraps the full machine-wide
Steam client (`bootstrap_native_steam`).

This proves the Steam pipe error and the Rockstar failure are TWO independent
issues. The Rockstar Launcher still shows "Failed to connect to the Rockstar
Games Library Service", and `RockstarService.exe` still loops every 10 s with
`Last error: 5 (Access is denied)` even with: native Steam, the qualified old
Launcher (101103150 = 1.0.110.3150), old Social Club (2.4.0.302), matching
Launcher/Service versions, and Rockstar CDN reachability. ProcMon shows no
file/registry/pipe ACCESS DENIED; the denial is API-level (token/impersonation
or Rockstar's VM/anti-tamper check).

Rockstar officially does not support virtualized environments
(support.rockstargames.com "Attempting to run Rockstar Games titles under
emulation or virtual machines"). Next step: capture the exact denied
operation with RPC/token tracing during a live Launcher connection, or obtain
a known-good snapshot of the last working Launcher/Service binaries.

The four other Rig 2 slots remain on `20261211T1740Z`; warmc2 canary
maintenance windows were cleared after the test.

## Update `2026-12-11 16:40 UTC` — Rockstar Launcher DRM service blocks gameplay

Runtime `20261211T1310Z` now covers every pre-Launcher step end-to-end:
Steam auto-login (owner local.vdf seeded per slot), the 52.6 MB depot update,
dynamic Rockstar prerequisites from `installscript_sdk.vdf`, Steam firewall
rules (no more "Allow access" prompt), and the update-then-launch reorder.
The launch reliably reaches `PlayGTAV.exe` -> `Launcher.exe` ->
`SocialClubHelper.exe`.

The remaining blocker is the Rockstar Launcher DRM handoff:

- `RockstarService.exe` (LocalSystem, "Rockstar Game Library Service") loops
  every 10 s with `Last error: 5 (0x5): Access is denied.` right after the
  customer Launcher connects. The Launcher then shows "Failed to connect to
  the Rockstar Games Library Service" (or a windowless Launcher on some
  slots).
- On warmc2/warmc1 the Launcher UI eventually rendered and showed the
  official dialogs (COOKIE NOTICE -> Cloud Saves), but the WebRTC stream is
  pinned to the Steam window, so the owner cannot see/click them, and the
  operator OCR-click helpers could not activate the CEF buttons.

Next fixes to attempt (in order):
1. Fix `Get-CustomerStreamWindow.ps1` auth-window selection so the Rockstar
   Launcher/SocialClubHelper window wins over the generic Steam window when
   both are visible.
2. Trace the RockstarService denial with Sysinternals ProcMon (or RPC
   auditing) and grant exactly the denied resource; do not weaken seat
   isolation. Candidates: Steam IPC pipe DACL, or the portable-profile token
   used for the Steam entitlement check.
3. Make CEF dialog interaction work (real input injection into the selected
   window) so EULA/Cloud-Saves/Cookie notices can be accepted.

Owner outcome: everything before the Rockstar Launcher is now automated; the
final DRM handoff still needs the fixes above before real gameplay.

## Update `2026-12-11 12:00 UTC` — Rockstar Launcher service blocks gameplay

Everything up to the Rockstar Launcher is now working on runtime
`20261211T1130Z`: Steam auto-login persists after the owner ticked "remember
password", the depot update commits, the prerequisites are installed from the
updated `installscript_sdk.vdf`, and the launch reaches
`PlayGTAV.exe` -> `Launcher.exe`.

The remaining blocker is the Rockstar Launcher itself. The depot update
shipped a newer Launcher installer (`101113202`, 1.0.110.3150) that
self-upgrades on first run to `1.0.111.3202`. After the upgrade the SYSTEM
`RockstarService.exe` loops every 10 s with `Last error: 5 (0x5): Access is
denied.` The Launcher renderer (Social Club) connects over IPC, but the game
window `GTA5_Enhanced.exe` never appears and Steam keeps failing
`-applaunch` with `AppError_16` (`WaitingPrevProcess`). Disabling
`Rockstar Service` does not help.

Hypothesis to verify next (needs ProcMon-level evidence): the new
RockstarService cannot act on behalf of the limited `pcg-client` seat in the
portable-profile VM, or cannot reach the customer's Steam session for the
entitlement check. Possible fixes: pre-bake the Launcher's first-run upgrade
and service state into the golden image during provisioning, or find and
grant the exact denied resource. Do not bypass Rockstar authentication.

The current GTA launch window is 600 s (commit `876515d`); the standard
catalog window is unchanged. Update-then-launch reorder is commit `95ee4a5`;
EULA acceptance tooling is `scripts/accept-customer-eula.py`.

## Update `2026-12-11 10:25 UTC` — update fix verified; Steam auto-login lost in profile reset

The Steam "Update Required" blocker is now solved end-to-end. In the owner
session `2c1be990` (warm01) the depot update downloaded and committed
(`GTA_CONTENT_READY:4:52588320/52588320`) and the launch moved past
`ShowEula` into `CheckShaderDepotManifest`/`RunningInstallScript`.

The remaining blocker is Steam authentication: the owner's portable profile
was reset on 10 Dec (corrupt CRC) and the remembered Steam credential was
lost. `loginusers.vdf` still lists the account with `AutoLogin=1` and
`RememberPassword=1`, but Windows has no stored Steam credential
(Credentials folder and Vault are empty) and `ActiveUser=0`, so Steam shows
the login window instead of auto-logging in. The owner must sign in once and
tick "remember password"; the credential then persists in the portable
profile. Do not attempt to bypass Steam login.

The Rockstar SDK depot (1899671) also raised the required prerequisite
versions (Social Club 2.4.0.319, Launcher 101113202). `Prepare-GtaPrerequisites.ps1`
now parses `installscript_sdk.vdf` instead of hardcoding versions, and
`launch_game()` re-runs prerequisites right after the content update commits.
Runtime `20261211T1000Z` is deployed on all five Rig 2 slots.

New tooling for operator-driven EULA acceptance (runs in the limited customer
session via CustomerConsole + UI Automation, never touches credentials):
- `guest/windows/Accept-CustomerEula.ps1`
- `scripts/accept-customer-eula.py <slot-name>`

Owner return path: start a session, sign in to Steam once with
"remember password", then accept the Steam/Rockstar EULA. The helper above
can click the official accept buttons from the operator side.

## Update `2026-12-11 09:40 UTC` — GTA Enhanced update forced; Rig 2 rolled; Rig 3 policy applied

The GTA V Enhanced blocker was the Steam global scheduler delaying the depot
1899671 (Rockstar Launcher) update for a title with no per-user play history
("Update Required, Fully Installed (Update delayed for ~12.5 days)"). Current
SteamDB public build is still `25971420`, but depot 1899671 is newer than the
sealed library. The warm path already mounts the library as a disposable
writable NVMe overlay, so the update can be applied in-session.

Fix (runtime `20261211T0920Z`, commits `22c60c8`, `b36bdf7`):

- `WindowsSender.prepare_gta_steam_update()` patches
  `G:\SteamLibrary\steamapps\appmanifest_3240220.acf` before Steam starts:
  `AutoUpdateBehavior=2` (high priority), `AllowOtherDownloadsWhileRunning=1`,
  `ScheduledAutoUpdate=0`, and writes `config.vdf` with
  `AllowDownloadsDuringGameplay=1`, `DownloadThrottleKbps=0`,
  `AutoUpdateWindowEnabled=0`.
- `wait_for_gta_content()` now waits up to 480 s and fires
  `steam://install/3240220` once if Steam still reports an update-required
  state, then keeps polling for the game process.
- Warm idle-miner provisioning tolerates a policy-disabled Windows Defender
  service (`0x800106ba`); the Pearl exclusion is now best-effort and only runs
  while WinDefend is actually running. This fixed a re-provision crash on
  worker restart.

All five Rig 2 warm slots are rolled to `20261211T0920Z` and report
`ready for leases` / `idle`. Rig 1/3/4 are pinned out via maintenance windows
so the owner's GTA session lands on Rig 2.

Rig 3 audit (subagent, `docs/RIG3_PCIE_AUDIT_20261211.md`): 6 physical RTX
5080s confirmed. The new card is `0000:43:00.0`
(`GPU-8473b220-75da-33f4-79f5-a1c442d95226`). The bifurcated pair `42+43`
shares IOMMU group 32 without ACS, so Varianta B applies: both are
`MINING_ONLY`. Control-plane migration `windows-gpu-policy.sql` adds the
per-GPU policy (`GAMING_AND_MINING`/`MINING_ONLY`/`MAINTENANCE`/
`UNAVAILABLE`) to `windows_catalog_slots` and `gpu_inventory`, excludes
`MINING_ONLY` slots from allocation, and derives capacity from healthy
gaming-eligible GPUs: 18 eligible + 2 mining-only (commit `820dc97`).

Next: owner validates the full GTA V Enhanced flow personally on
CloudGaming.ro (Steam login -> Rockstar login/EULA -> gameplay at 1440p60).

## Update `2026-12-10 18:25 UTC` — GTA reaches Steam login; game launch blocked by Steam "Update Required"

The owner successfully signed in to Steam in a real session (the full auth
surface now streams and the DataChannel/WebRTC answer was accepted), then the
session ended because the game launch preflight failed:

`GTA_CONTENT_TIMEOUT: AppID 3240220 state changed : Update Required, Fully
Installed (Update delayed for 1077527 secs)`

This is the long-standing "Steam Update Required" issue: the GTA V Enhanced
content is marked "Update Required" and Steam's download scheduler has delayed
the update (~12.5 days). The fix is to force the update before/at launch:
disable Steam's download scheduling (`download_delay_enabled 0`,
`AllowDownloadsDuringGameplay 1`) and/or trigger
`steam://download/3240220` + `app_update 3240220` (steamcmd) in the game
preflight, then verify the content manifest before `launch_game()`.

Everything else for the GTA path is now working: profile (recreated clean),
`local.vdf` directory creation, capture manifest self-heal, `pilot_pixels`,
routing to Rig 2, Defender/Update disable, and the warm-worker QGA staleness
diagnostic. The release is `20261210T1755Z` on all five Rig 2 slots.

Housekeeping done today: owner (1) and QA (158) portable profiles reset
(corrupt CRC); ~73 GB of orphaned VM overlays and stale incoming transfers were
removed to satisfy the storage admission check. Rig 1/3/4 are under maintenance
windows; the catalog is pinned to Rig 2.

## Update `2026-12-10 16:50 UTC` — streaming fixed; warm-worker VM-reference staleness blocks GTA

All streaming bugs are fixed and committed on `streaming-performance-20261207`:
- `gta_pilot` profile field (frontend/backend mismatch),
- Steam capture manifest self-heal,
- `pilot_pixels` conditional attach,
- GTA routing: `game_library_builds` rig2 entry + maintenance windows pinning
  the catalog to rig2,
- profile CRC corruption (accounts 1 and 158 profiles reset; backups kept as
  `profile.qcow2.corrupt-*`),
- Defender + Windows Update disable (`guest/windows/Disable-QASecurity.ps1`,
  run in the permanent setup).
Release `20261210T1242Z` is wired to all five Rig 2 warm slots via the
`99-canary.conf` drop-ins.

**Blocking issue (NOT caused by the streaming changes):** ~10-15 minutes after
a warm worker reaches "ready for leases" (or after it processes a session), its
periodic `verify_owner()` -> `load_running()` -> `_verify()` -> `lstat(qmp.sock)`
raises `FileNotFoundError`, logged as "Windows controller unavailable
(FileNotFoundError); retrying". The QEMU processes themselves stay alive and
their `qmp.sock`/`agent.sock` exist on disk, so the worker's in-memory
`runtime.sockets` is pointing at a STALE VM directory (uuid) while QEMU runs in
a different one. The worker then stops picking up new sessions. Deleting stale
`.sock` files and restarting workers does not prevent recurrence.

Likely fix path: in `windows_qemu.py` (`load_running` / `_verify`) or the warm
bootstrap, re-resolve the current running QEMU directory instead of trusting
the cached `runtime.directory`, and make `verify_owner` recover (re-reconcile)
rather than fail closed. Do not fix this by masking the FileNotFoundError.

Current state: 4 of 5 Rig 2 slots healthy; warm81 and warm82 have been placed
under slot maintenance windows because their workers hit the staleness bug.
The QA account (158) and owner (1) profiles are reset and clean.

## Update `2026-12-10 10:25 UTC` — GTA auth surface fixed; Rig 2 rolling to 1015Z

The GTA session was crashing in `observe()` with `Expected an approved Steam
capture manifest entry` because every Rig 2 slot's `capture-executables.json`
was stale (it had `steam`/`GTA5_Enhanced`/`SocialClubHelper` but not
`steamwebhelper`). Fixed in `windows_sender.py`: a missing entry is now added
after Authenticode validation (fail-closed otherwise). Deployed as release
`20261210T1015Z`; drop-ins now point all five Rig 2 warm slots at it and the
workers are restarting (warm01 already live).

Verified on warm01: the GTA session now launches Steam and selects the auth
window (`selected auth window ... media generation 2`), i.e. it reaches the
Steam login surface without credentials/EULA. The auth -> gameplay transition
is still unverified because it requires the owner's Steam/Rockstar login and
EULA; the owner is cleared to test personally. QA auth renewed (account 158,
token in `runtime/qa-auth-current.json`).

Remaining before the owner test is smooth: confirm all five slots finish
re-warming on `1015Z`, and be ready to debug the auth -> gameplay transition
and Rockstar `ERR_NO_LAUNCHER`/hardware-render checks after the owner signs in.

## Update `2026-12-10 08:25 UTC` — profile-drive fix validated: 20/20 transitions

The warm-profile lifecycle fix is now validated on `warm01` (release `2134Z`)
with the minimum requested transition matrix: **20/20 passed** — 10 normal
stops + 10 abrupt client disconnects, each followed by a clean next session.
Zero `Profile drive letter is occupied` crashes, worker `NRestarts` stayed at
1, and every ready time was 82-136 s. Harness:
`scripts/qa-session-transitions.cjs`; evidence:
`docs/evidence/transitions-20-20261210T0758Z/transitions.json`.

Important correction to the previous session's "sender exited before first
frame" observation: it was a harness artifact. `qa-start-session.cjs` only
POSTs the session and never loads the player page, so the browser never answers
the WHIP offer and the sender gets 503. The real benchmark
(`qa-input-to-present.cjs`, which navigates to the player) works: 200/200 valid,
P50 176.1 ms on the MacBook this morning. The sender/pipeline is not broken.

Mining note: the warm slot mines *inside* the guest (a `miner` process runs in
the Windows VM and the worker fences it via QGA `CheckShare`); the host
`pearl-gpu-*` docker containers are a separate/legacy path and are `Exited`.
The guest `miner` process was confirmed running after the 20 transitions, so
the warm-slot mining mechanism is working. Still confirm a formal
`MINER_SHARE_ACCEPTED` receipt at the end of the rollout.

Startup waterfall (warm01 `run_warm_lease`, averaged across the 20 transitions):
seat_ready ~17 s (Pearl quiesce + profile attach/activate), prepare_pattern
~26 s (profile bind 5.8 + console switch 14.5 + sender prep 6), virtual display
~19 s (VDD create after logon), DWM 6 s, then sender dispatch + WHIP + first
decoded frame ~17 s. First frame 82-136 s from lease. Levers: VDD create is
intentionally after customer logon (`deferred-after-customer-logon`) so it
cannot run parallel to the console switch; its `create-vdd` + `mode` polling
dominates the 19 s. Console switch 14.5 s is Windows logon (pre-initialized
profile). Sender dispatch -> first frame ~17 s is GStreamer + WHIP/ICE +
browser decode. Next: instrument each sub-stage, then target VDD create and
sender-prep; no trivial sleeps were found.

## Update `2026-12-09 21:58 UTC` — profile-drive fix deployed on warm01 canary

The profile-drive lifecycle fix is committed (`1bb527d`) and deployed as a new
canary release `/opt/cloudgaming-windows-all-20261209T2134Z`, wired to `warm01`
only via `/etc/systemd/system/pcg-v2-windows-catalog@warm01.service.d/99-canary.conf`.
The other 18 slots still run the previous release through the `current` symlink.
Rollback: remove the drop-in and restart warm01.

Validation so far (warm01): after a forced client kill (abrupt disconnect) and
an API stop, the next session started cleanly — no `Profile drive letter is
occupied` crash. The full 20-transition matrix is still required before rollout.

Two cautions observed during validation:
- The first deploy had a bug in the idempotent `attach()` (QEMU returns
  `"Failed to find node ..."`, which is NOT matched by `"not found"`); fixed in
  `2134Z` by also matching `"failed to find node"`.
- After the worker crash-loop re-created the VM several times, two consecutive
  sessions now fail with `Synthetic Windows sender exited before the first
  frame` (cleanup is still clean). This is a guest-side sender failure, likely
  from the churned VM; it needs a clean full re-warm or VM recreation before the
  next validation round. It is separate from the profile-drive fix.

QA auth: owner QA admin account 158 entitlement renewed and a fresh login token
is in `runtime/qa-auth-current.json` (gitignored). Revoke after testing.

## Update `2026-12-09 21:20 UTC` — WAN re-measured; DataChannel tail is network, not platform

MacBook WAN 1440p60 (CDP restored, fresh QA token, 200/200 valid):
**input-to-present P50 176.6 ms, P95 374 ms, P99 484 ms, min 127.9 ms**;
RTT 23 ms, jitter 7 ms, jitter buffer 14.8 ms, decode 2.8 ms (hardware),
0 packet loss. Evidence:
`docs/evidence/input-to-present-macbook-20261209T2105Z-1440p/`.

DataChannel clock probe on the MacBook during 1440p60 video (399 probes):
**RTT P50 34 ms, P95 76 ms, P99 115 ms, max 191 ms**; server dispatch 0.32 ms;
`bufferedAmount` was 0 on every probe and there were zero long tasks.
Evidence: `docs/evidence/datachannel-clock-macbook-20261209T2112Z/`.
The earlier 2.5-4.8 s tail was therefore NOT server, NOT SCTP congestion and
NOT browser main-thread: it is the MacBook's WAN/WiFi path (transient), and it
varies run-to-run on the same platform. Video streaming does not measurably
degrade the control channel when the link has headroom.

Fixes applied (uncommitted, not yet deployed) for the profile-drive crash:
- `windows_warm_seat.py`: `checkout()` now always calls `volume.detach()` in a
  nested `finally`, so a failed guest cleanup no longer leaves P: attached.
- `windows_profile_volume.py`: `activate()` offlines a stale QEMU profile disk
  holding P: instead of throwing; `detach()` is idempotent (tolerates an
  already-offline/missing disk and a missing QEMU device/node).
These must be built into the canary release and validated with >=20 forced
disconnect transitions before rollout.

Startup note: the worker's `ready` timing (112-218 s) is misleading — it is
the session END time because `run_pattern` blocks until the customer stops.
Real first frame is `stream_state` (~70 s) + `synthetic browser frame verified
after ~31 s` = ~102 s. The dominant cost is guest_ready (~45 s) and virtual
display (~19 s) before the sender dispatches.

## Update `2026-12-09 21:05 UTC` — full latency budget closed with direct QPC joins

Direct same-clock QPC joins over 200 markers (LAN/local benchmark,
`docs/evidence/input-to-present-local5-20261209T2056Z-1440p/`) now close the
server-side budget. All server stages are measured, not derived:

| Server stage (QPC) | P50 |
|---|---:|
| DataChannel receive -> injection end | 2.35 ms |
| injection end -> app `WM_KEYDOWN` (`MARKER_EVENT`) | 5.90 ms |
| app event -> `Present` | ~5-16 ms (phase-locked to 60 Hz) |
| Present -> WGC capture (`trace_selected`) | 3.95 ms |
| capture -> NVENC -> packetize -> pacer out | 12.98 ms |
| **total server (receive -> RTP sent)** | **~35 ms** |

The earlier ~85 ms "WGC capture" attribution and the ~50 ms "inject->event"
attribution are both **wrong**. The full GStreamer send path
`selected -> pacer_out` is 12.98 ms (pacer 4.7 ms, NVENC 6.9 ms, the rest
~1 ms). The synthetic swapchain is NOT a significant contributor.

LAN input-to-present is **115-119 ms P50** (200 valid, three runs). Its budget:
server ~35 ms + browser playout ~35 ms (jitter 10.6 + decode 8.9 + compositor
~15) + transport ~45 ms. The ~45 ms transport on the "local" rig-host browser
is inflated by the `srflx` hairpin through the public IP (media stats show
`localCandidateType/remoteCandidateType = srflx`, RTT 1 ms is the ICE ping,
not the media path); this is not a true LAN media test.

DataChannel RTT (clock probe, full dispatch path): **2.2 ms P50, no tail** on
the rig-host browser; **43 ms P50, P95 2.5 s, P99 4.8 s** on the MacBook WAN
(`docs/evidence/datachannel-echo-20261209T2010Z/`). Server dispatch is 0.23 ms
median. The MacBook tail is WAN/WiFi/network-specific, not a platform bug;
it is the leading explanation for the benchmark's near-one-second P99
outliers. The DataChannel one-way on WAN is ~21 ms vs the ~8 ms ICE one-way,
so SCTP adds ~13 ms over ICE (Chrome-side usrsctp behavior, not ours).

Conclusion: the server is already ~35 ms and well-optimized. The remaining
148-167 ms WAN latency is dominated by browser playout (~35 ms) and WAN
transport (DataChannel 21 ms + video 8 ms + network jitter/tail). The 50-60 ms
target needs hardware decode (MacBook M1 Pro H.264 HW), a bounded jitter
buffer, and a low-loss network; it is not reachable by further server-side
tuning alone.

Also reproduced: an abnormal session end (browser/tunnel drop) leaves the
profile drive attached, and the next session crashes the worker with
`RuntimeError: Profile drive letter is occupied` (in
`windows_profile_volume.py` `activate()`). Full slot re-warm costs ~8 min.
Root cause is in the worker's cleanup-on-abnormal-end, not the profile disk.

## Update `2026-12-09 20:27 UTC` — DataChannel tail measured; slot crash reproduced

The MacBook CDP tunnel dropped again mid-run, so the local (Rig 2) headless
Chrome path was used instead. Two evidence-backed findings:

1. **DataChannel has a heavy tail; server dispatch is not the cause.**
   The `clock:<id>` probe goes through the full dispatch path (Receive ->
   mailbox -> inputReady -> reply in the loop). Over 136 received probes at
   260 ms spacing: server processing `replyMs - recvMs` was **P50 0.23 ms,
   P99 1.86 ms, max 7.3 ms**, but the DataChannel RTT was **P50 43 ms,
   P95 2532 ms, P99 4807 ms** (19/136 probes > 1 s). The seconds-long stalls
   are therefore in the SCTP/transport/browser path, not in PilotGst. This is
   the leading explanation for the benchmark's near-one-second P99 outliers.
   Evidence: `docs/evidence/datachannel-echo-20261209T2010Z/echo-raw.json`.
   Median one-way input transport is ~21 ms (vs the ~8 ms ICE one-way), still
   not enough to close the ~90 ms median residual; the tail and the median
   residual are two separate problems.

2. **A rapid session transition crashes the warm worker.**
   When a session dies abnormally (browser/tunnel drop, so the client never
   calls stop), its profile drive is left attached. The next session then
   fails activation with `RuntimeError: Profile drive letter is occupied`,
   the worker exits (systemd restart counter reached 2), and the slot must
   fully re-warm. Reproduced at 20:22 UTC starting benchmark
   `4663fc07` right after the orphaned echo session `166063a3`. The slot was
   recovered by calling `POST /api/sessions/{id}/stop` for the orphaned
   session. This is a startup/reliability bug to fix (detach profile drive
   before activating a new one; tolerate an occupied drive letter).

`scripts/qa-datachannel-echo.cjs` was rewritten to send `echo:` on both the
motion and control channels, record `bufferedAmount` before/after each send,
run burst (~10 ms) and realistic (~180 ms) phases, run the `clock:` dispatch
probe, and log long tasks. `PilotGst.cs` echo handler now accepts the control
channel (replies stay on the motion channel). Both are uncommitted as of this
update.

Next: re-establish the MacBook tunnel and re-run the echo probe on the
MacBook (to split browser-main-thread vs network tail), then collect >=200
renderer markers for the Present->capture distribution via a local
benchmark run once the slot is re-warmed.

## Update `2026-12-09 22:20 UTC` — capture is ~5ms; the residual is input transport

Direct QPC correlation of the renderer's `PCG_QA_MARKER_PRESENT` with the
`trace_selected` capture output shows **Present → capture is ~4-7 ms**, not the
~85 ms previously inferred. The GStreamer pipeline after capture is ~8 ms
(convert 0.2 + NVENC 6.9 + parse 0.1 + queue 0.1 + packetize/pacer 0.3).
DXGI desktop duplication measures the same as WGC (166.9 vs 167.5 ms), and the
synthetic swapchain is already minimal (`BufferCount=2`,
`SetMaximumFrameLatency(1)`, `Present(1,0)`).

`requestVideoFrameCallback.receiveTime` is a DOMHighResTimeStamp on the
`performance.now()` timeline (its delta to `presentationTime` equals the
jitter+decode+compositor path, ~35 ms), so `receiveTime - sendAt` (~132 ms) is
a valid browser-clock measurement. Subtracting the known server stages leaves
**~90 ms in the input transport (browser -> Windows DataChannel)**.

Two unordered SCTP variants were tried and reverted: the unreliable variant
drops the one-shot `input-ready` handshake and stalls the stage->video
transition; the unordered-reliable variant breaks the synthetic marker input
path. The ordered channel stays in production. The ~90 ms input latency is
therefore NOT proven to be SCTP head-of-line blocking.

A fast `echo:<id>` handler was added to `PilotGst.cs` and
`scripts/qa-datachannel-echo.cjs` sends 1000 probes to measure the DataChannel
echo RTT directly. It is ready but not yet measured: the MacBook CDP tunnel
(127.0.0.1:19222) dropped, and the host's own egress to the heavy gaming page
is flaky. Re-establish the MacBook tunnel, then run:

```bash
PCG_QA_CDP=http://127.0.0.1:19222 \
node scripts/qa-datachannel-echo.cjs docs/evidence/datachannel-echo < runtime/qa-auth-current.json
```

If the echo RTT is ~20-30 ms, the ~90 ms is a benchmark clock/attribution
artifact; if it is ~90 ms, the input path itself is the bottleneck.

Best measured result so far: E variant (pacer at nominal CBR, NVENC VBV 150,
encoded queue 2) **P50 148.9 ms** (baseline 167.5 ms). Jitter target returned
to Auto.

## Update `2026-12-09 20:45 UTC` — WGC capture is the dominant latency; pipeline is ~8ms

E variant (pacer at nominal CBR, NVENC VBV 150 kbit, encoded queue 2, 10 ms
jitter target) measured on the MacBook: **P50 148.9 ms, P95 306.7 ms, P99
420.4 ms, min 94.3 ms, 200/200 valid, 0 loss/drop/freeze, RTT 16 ms**. That is
only ~19 ms better than baseline A (167.5 ms) and confirms the pacer/VBV/queue
changes were not the main lever.

Direct per-stage trace (`docs/evidence/input-to-present-E-trace-20261209T2037Z-1440p/gta-pipeline-timing.log`)
shows the GStreamer pipeline after capture is tiny:

| Stage | P50 |
|---|---:|
| trace_selected -> encode_in (convert + raw queue) | 0.2 ms |
| encode_in -> encode_out (NVENC) | 6.9 ms |
| encode_out -> parse_out (h264parse) | 0.1 ms |
| parse_out -> pay_in (encoded queue) | 0.1 ms |
| pay_in -> rtp (packetize + pacer) | 0.3 ms |

So convert+NVENC+parse+queue+packetize+pacer is **~8 ms total**. The ~85 ms
unaccounted latency is the WGC capture delivery itself (D3D11 Present -> the
d3d11screencapturesrc frame output), i.e. the Windows Graphics Capture API
frame pool + DWM composition, roughly 5 frames at 60 Hz. `MinUpdateInterval`
(4 ms) only affects the update-check cadence, not the delivery latency.

Path to <100 ms: reduce the WGC delivery latency. Options, in order of
expected impact:

1. Patch `gstd3d11winrtcapture.cpp` `CreateFreeThreaded` to a 1-2 frame pool
   (needs the GStreamer 1.28.9 source + the MinGW/MSVC build used for the 4 ms
   plugin; the reviewed build artifacts are under `guest/windows/qa-patches/`).
2. DXGI desktop duplication (`capture-api=dxgi`) which skips DWM composition
   and the WGC pool, at the cost of capturing the full monitor instead of the
   isolated game window (security tradeoff; `$PilotDxgi` exists but targets the
   single NVIDIA monitor used by GTA, not the synthetic VDD pattern).

Neither is yet qualified; do not roll out E alone as a latency fix.

## Update `2026-12-09 17:15 UTC` — baseline measured; num-buffers confirmed as the EOS bug

Combined low-latency variant (E) is staged and deployed on `warm01` for a
direct before/after test against baseline A (P50 167.5 ms):

- NVENC CBR VBV `350 -> 150 kbit` (less encoder buffering).
- Direct pacer `estimated-bitrate` at nominal CBR (`pacedKbps*1000`, was 800)
  so webrtcbin does not start with a standing backlog.
- Encoded `queue` `max-size-buffers 4 -> 2` (no leaky; backpressure propagates
  to the raw queue whose `leaky=downstream` drops old pre-encode frames).

`nvd3d11h264enc` confirmed via gst-inspect: `rc-mode cbr-ld-hq` is deprecated,
`zerolatency=true` is already set, and `vbv-buffer-size` is the CBR HRD buffer.
`num-buffers` on `d3d11screencapturesrc` is `GstBaseSrc` EOS-after-N and is
removed; there is no WGC frame-pool property on the element.

Five additional dedicated QA admin accounts are provisioned for the 5-account
first/second-login validation at 20:00 (accounts 172–176, tokens and QA
entitlements valid 8 h; their profile volumes are created on first checkout).
The host cannot self-serve the IPv4 challenge for the direct-UDP media path
(the proof endpoint is gateway-scoped), so the browser-verified part of the
validation, A→B→A isolation and A/B/C/D/E latency runs require the MacBook
browser, which the owner will free up at 20:00.

The first clean MacBook 1440p measurement is in (baseline A, no speculative
media changes):

| Metric | Result |
|---|---:|
| Input-to-present P50/P95/P99 | `167.5 / 273.5 / 322.8 ms` |
| min / max | `118.3 / 367.2 ms` |
| Valid / expired | `200 / 0` |
| RTT | `21 ms` |
| Decode P50 | `2.5 ms` |
| Jitter buffer | `17.4 ms` |
| Packet loss / dropped / freeze | `0 / 0 / 0` |
| Frame pacing P50 | `16.9 ms` |

Evidence: `docs/evidence/input-to-present-baseline-A-20261209T1645Z-1440p/`.
This reproduces the historical `170.3 ms` P50, so the benchmark path is
reproducible. `inputSendToVideoReceiveMs` P50 is `132 ms`; subtracting the
known stages still leaves ~90-100 ms in capture + conversion + NVENC +
packetization, which the fixed per-stage trace will now confirm directly.

`num-buffers=3` was confirmed via `gst-inspect-1.0 d3d11screencapturesrc`:
"Number of buffers to output before sending EOS (-1 = unlimited)". It was the
cause of the frozen stream after three frames and is removed. The element has
no WGC frame-pool property; buffering is controlled by the downstream
`queue` elements, WGC `MinUpdateInterval` (4 ms), NVENC VBV and the GCC pacer.

Startup waterfall (warm prep is now at target):

```text
Warm synthetic lease: network 0.01s, profile 4.34s, console 10.18s,
                      guest 4.96s, total 19.50s
sender dispatched -> first browser frame: ~20-23s
```

The console switch that previously timed out at 260 s is now ~10 s. A LAN
stream-continuity probe (`scripts/qa-stream-continuity.cjs`) was added but the
host's own Cloudflare egress is intermittently broken (IPv6 flake), so
continuity checks should run from the MacBook browser or after fixing host
egress. Next: A/B/C/D/E on the MacBook with `gta-pipeline-timing.log`, then
5-account profile validation + A→B→A isolation.

## Update `2026-12-09 16:30 UTC` — startup fixed; first READY reached

Fresh-account startup is now working end-to-end. A new golden image was built,
verified and wired into `warm01` only:

```text
/var/lib/pcg-windows-catalog/assets/windows-win11pro-26300.9457-warminit-20261209T1535Z.qcow2
SHA256 0980114fc972e5c7e9fde31729d60d5076bd6cde3ce120c40e3921ec2ee48726
```

It contains an initialized `C:\Users\pcg-client` profile (NTUSER.DAT and
UsrClass.dat ~1.25 MB each) with the boot autologon state removed
(`AutoAdminLogon=0`, `ForceAutoLogon=0`, no `DefaultUserName`, LSA
`DefaultPassword` and seat secret cleared via `Initialize-GoldenProfile.ps1`).
The original golden `windows-win11pro-26300.9457-242c709b.qcow2` is untouched;
rollback is a warm01 config revert plus the software `1628Z` symlink.

With the new golden and `Set-PortableSeatProfile.ps1` seeding the portable
profile from the initialized native profile (accepting a partial robocopy when
the hive arrived), session `a9feaab0` reached **READY**:
`BOOTING_VM 16:19:19 → PREPARING_STREAM 16:20:11 → READY 16:20:45`. The
console switch, portable-profile first logon, VDD attach, synthetic 2560x1440
sender dispatch and browser media all succeeded.

Remaining benchmark blocker (separate from streaming): the QA marker
readback reported "A stable synthetic marker is unavailable" right after READY,
so the 200-sample loop never started. The video path is live; this is the
`qa-input-to-present.cjs` marker scan (canvas readback at a fixed region) or
the pattern-app marker going stale. Next: confirm the pattern marker is being
rendered/updated at 2560x1440 and re-run; then A/B/C/D/E with
`gta-pipeline-timing.log`.

QA account `158` token/entitlement remain active; revoke SQL is in the earlier
handoff entry. Only `warm01` runs the new golden; the other 18 slots are on
stable `1628Z`/`1124Z`.

## Update `2026-12-09 15:20 UTC` — startup fix must live in the golden image

The console-switch stall is fully root-caused. Proof from live slots:

- A **native** seat logon (`C:\Users\pcg-client`) completes in ~20 s and grows
  the profile from ~2 MB to ~1 GB (`UsrClass.dat` + full `AppData`).
- A **portable** first logon (`P:\Profile\Windows` seeded from the raw
  `C:\Users\Default`, which is ~2.5 MB and never initialized) never completes,
  which is what made every fresh-account benchmark fail before video.

Fix direction implemented on branch `streaming-performance-20261207`:

- `Initialize-QACustomerProfile.ps1` — one-time native seat logon at prewarm.
- `Set-PortableSeatProfile.ps1` — seed `P:\Profile\Windows` from the
  *initialized* native profile (`C:\Users\pcg-client`) instead of `Default`.
- `windows_warm_guest.py` — hooks the native-login prewarm into `prewarm()`.
- Bind timeout 30→300 s, switch loop 180→300 s, wrapper 260→380 s (diagnostic
  only), plus a `switch-error-minimal.txt` receipt on the portable volume.

**Remaining blocker:** the initialized native profile lives on the per-boot
`session.qcow2` overlay, not the golden base. On the prewarm VM shutdown (or a
worker restart) that overlay is discarded, so the seed reverts to the
uninitialized golden profile (`NTUSER.DAT` observed at 0 bytes). The durable
fix is to commit an initialized `C:\Users\pcg-client` into the golden base:

```text
/var/lib/pcg-windows-catalog/assets/windows-win11pro-26300.9457-242c709b.qcow2
```

Procedure: boot a scratch VM from that base (no session overlay), run
`Initialize-QACustomerProfile.ps1`, log off cleanly, shut down, then
`qemu-img commit` the overlay back into the base (or rebuild the base from the
reviewed seed). Validate the committed base contains no credentials, Steam
tokens, personal data or session identifiers before any rollout.

Canary release `1440Z` (built from this branch) is at
`/opt/cloudgaming-windows-all-20261209T1440Z`; the current symlink points there.
Rollback: `ln -sfn /opt/cloudgaming-windows-all-20261208T1628Z
/opt/cloudgaming-windows-all-current` and restart the slots. Only `warm01` was
touched; the other 18 slots still run `1628Z`/`1124Z`. QA account `158` token
and entitlement are still valid (revoke SQL is in the previous handoff entry).

## Update `2026-12-09 14:15 UTC` — startup blocker isolated to first portable-profile logon

Latency code is committed and a new canary release `20261209T1350Z` is built and
deployed to `warm01` (`/opt/cloudgaming-windows-all-current` -> `1350Z`). It
carries `num-buffers=3`, NVENC VBV `150`, pacer at nominal CBR, live
`FlushTrace()`, a 300 s console-switch loop, a 380 s switch wrapper, and a
minimal `switch-error-minimal.txt` receipt on the portable volume.

The MacBook CDP tunnel (`http://127.0.0.1:19222`) and a temporary QA login for
dedicated account `158` are working. Every benchmark attempt still fails before
the first video frame at the **Windows console switch**: the idle→customer
switch either times out or reports "console owner was lost", and the reboot
fallback loses QGA. Root cause narrowed to **auto-logon of a freshly seeded
portable profile never completing**. The LSA seat secret enrolls correctly,
and `Set-PortableSeatProfile.ps1 -Bind` seeds `P:\Profile\Windows` from
`C:\Users\Default`, but `Default` is an *uninitialized* profile (~2.5 MB) and
the Profile Service first-logon stalls under five-VM contention. The stable
benchmark this morning worked because it used the owner's fully-initialized
31 GB profile.

The durable fix is a **pre-initialized, clean profile template**: initialize
`C:\Users\pcg-client` once on the golden image (log in natively, then clean
it), and make `Set-PortableSeatProfile.ps1 -Bind` robocopy that template
instead of `C:\Users\Default`. No credentials, Steam tokens, personal data or
session identifiers may be in the template. The timeout extension is
diagnostic only and must not be treated as the solution.

QA cleanup (revoke account 158 access) when testing is done:

```sql
DELETE FROM login_tokens WHERE account_id=158;
UPDATE qa_session_entitlements SET disabled_at=now() WHERE account_id=158;
```

Stable rollback remains `/opt/cloudgaming-windows-all-20261208T1628Z`; the
other 18 slots still run it (or `1124Z`). No latency number may be quoted yet:
the A/B/C/D/E runs are blocked until a fresh account can pass the console
switch.

## Update `2026-12-09 13:00 UTC` — latency attribution corrected; capture/encode is the bottleneck

Independent review of the 1440p evidence found that the previous session
**misattributed the dominant latency to the DataChannel**. The field reported
as `dataChannelToReceiveMs` was computed from
`requestVideoFrameCallback.metadata.receiveTime - RTCDataChannel sendAt`, i.e.
it measures *input send → the response video frame arriving at the browser*,
not DataChannel transport. It also mixes a media-timeline timestamp with
`performance.now()` without an epoch check.

The headline metric stays valid:
`presentationTime - keydownEventAt` is a correct software input-to-present
measurement (P50 170.3 ms). The server-side QPC stages are fast
(receive→inject 1.8 ms, render→present 16.2 ms) and the browser frame
receive→present stage is small (25.5 ms). Subtracting the known stages leaves
**~100 ms in WGC capture + GPU copy + NVENC + RTP packetization** — roughly six
60 Hz frames of stale-frame buffering. That, not the input channel, is the
primary bottleneck. The reverted "unordered control channel" experiment was
chasing the wrong component.

Conservative latency reductions are staged on the canary branch (not yet
released):

- WGC frame pool bounded to `num-buffers=3`.
- NVENC CBR VBV reduced `350 → 150 kbit`.
- The misleading benchmark field is renamed `inputSendToVideoReceiveMs`.

Full analysis: `docs/STREAMING_LATENCY_ROOT_CAUSE_20261209.md`.

The definitive per-stage fix still needs one fresh instrumented run that also
collects `gta-pipeline-timing.log` (absent from the 1136Z run). That run
requires a fresh QA entitlement and, for the WAN figure, the owner MacBook CDP
channel — both unavailable to this session.

## Update `2026-12-09 12:00 UTC` — localized Steam auth restored; canary only

The real owner-profile path now reaches the localized Steam WebHelper login
surface in native `2560x1440`. Session
`71630e0b-d076-4d28-824c-75e365f68e09` decoded the official login surface,
sent pointer movement/click through the production DataChannel, and showed no
Windows certificate or firewall prompt. No credentials or EULA acceptance were
performed. Evidence:

```text
docs/evidence/gta-auth-final-20261209T1142Z/
```

The candidate is `/opt/cloudgaming-windows-all-20261209T1124Z`; `warm01` is
the only restarted slot on it. Rollback remains
`/opt/cloudgaming-windows-all-20261208T1628Z`. The stable media profile is
native H.264 over direct UDP, with the reviewed WGC 4 ms capture plugin.
Candidate `SHA256SUMS` SHA-256 is
`b14e967ebc1ffa0b5acc767b5d621ec37e8a559ba9f8020a68558dee017c4367`.
Source tag is `streaming-performance-20261209-auth-latency-canary`.

Clean MacBook 1440p software input-to-present evidence:

```text
docs/evidence/input-to-present-final-20261209T1136Z-1440p/
200 valid / 1 expired
P50 170.3 ms / P95 585.9 ms / P99 945.2 ms
RTT 16 ms, decode P50 2.5 ms, jitter buffer 16.63 ms
0 loss / 0 dropped / 0 freezes
```

This is better than the immediately preceding queue experiment but worse than
the older `154.6 ms` baseline and still far from the `40–60 ms` target. A
concurrent lossy-network sample is preserved at
`docs/evidence/input-to-present-final-20261209T1148Z-1440p/` and contains
`6324` lost packets, `66` dropped frames and `11` freezes; do not pool it with
the clean result.

Startup remains open: synthetic warm lease preparation was `23.37–27.14 s`,
while the real auth request-to-first-decoded-frame was `189.548 s`. Steam
login is visible and interactive, but post-login Steam EULA and GTA gameplay
still require owner authentication. Do not call the fleet or release
qualified until the owner sees EULA, launches GTA, reaches a real gameplay
frame, and the A→B→A isolation gate passes.

Fleet Pearl audit after the canary run returned `19/19`
`MINER_SHARE_ACCEPTED` (`Rig 1 4/4`, `Rig 2 5/5`, `Rig 3 5/5`, `Rig 4 5/5`).
No active sessions were present at the final audit. The remaining 18 slots were
not restarted on the candidate.

Required rollback:

```bash
sudo ln -sfn /opt/cloudgaming-windows-all-20261208T1628Z \
  /opt/cloudgaming-windows-all-current
sudo systemctl restart 'pcg-v2-windows-catalog@warm01.service'
```

Do not delete the stable release. The current candidate is media-validated but
not gameplay-validated.

## Update `2026-12-09 01:00 UTC` — launch hardening; real EULA still gated

The owner GTA failure was fixed in code but is not yet qualified with the
owner's Steam authentication:

- Steam content preflight now gates the game surface until the update finishes.
- `ERR_NO_LAUNCHER`, crash and terminal windows are never READY candidates.
- Automatic direct `GTA5_Enhanced.exe -nobattleye` fallback was removed.
- Official Steam/Rockstar launch and the same session ID are preserved.
- Authentication input is keyboard-only; pointer, wheel and shortcut
  combinations are blocked before injection.
- Hardware readiness may use up to 45 seconds when progress continues.
- NVMe cleanup now offlines the guest disk before QEMU removal.

The canary real-profile test `911ec76d-9405-418b-853e-bb30a5c0794a`
reached `PREPARING_STREAM`, but Steam authentication/game-window discovery did
not complete within the guarded window. No EULA was accepted and no credentials
were entered. Steam EULA visual/interactive validation remains **NOT PROVEN**.

Candidate canary:

```text
/opt/cloudgaming-windows-all-20261209T0005Z
SHA256SUMS e567d309f589522b296aa4afbb8cf3bdd0f96c553d2b315845feb32c9d791174
```

The candidate was staged on Rig 2 and Rig 4. Only Rig 2 `warm01` and the
previously stale Rig 4 slot `41` were restarted on it. Rig 4 slot `41`
recovered successfully and the final heartbeat audit at `01:03 UTC` reported
all `19/19` slots `idle`, with the oldest heartbeat ten seconds old. The other
17 running slots still execute stable `20261208T1628Z`. Do not roll the
candidate to the fleet until the owner Steam/EULA path and an actual gameplay
frame pass.

Pearl verification initially produced `18/19` accepted shares. Rig 1 slot
`65` had a stale console owner despite an `idle` handoff. Restarting only that
slot restored the idle console; its first bounded audit returned
`MINER_SHARE_PENDING`, and the next audit returned
`MINER_SHARE_ACCEPTED`. Final state: `19/19` idle, `19/19` fresh heartbeats,
zero active sessions and a verified accepted share receipt for every slot.

Software input-to-present on the owner MacBook, using production DataChannel
input and `requestVideoFrameCallback`:

| Mode | Samples | P50 | P95 | P99 | Max |
|---|---:|---:|---:|---:|---:|
| 1440p H.264 direct UDP | `200 valid / 1 expired` | `154.6 ms` | `310.4 ms` | `404.1 ms` | `444.4 ms` |
| 1080p H.264 direct UDP | `200 valid / 1 expired` | `142.0 ms` | `284.4 ms` | `335.4 ms` | `445.3 ms` |

Decoder processing was only `2.5 ms` P50 at 1440p and `2.0 ms` P50 at 1080p.
The dominant delay was DataChannel input to first decoded response frame. Both
runs had zero loss, zero dropped frames and zero freezes. These are not
input-to-photon values. The `50–60 ms` target is not met.

Request-to-first-decoded-frame was `100.714 s` for the 1440p synthetic session
and `91.005 s` for 1080p. Warm preparation was `22–36 s` in recent sessions,
but complete startup remains over target.

Evidence:

- `docs/evidence/input-to-present-20261208T2345Z-rig2-rtx4090-1440p/`
- `docs/evidence/input-to-present-20261209T0032Z-rig2-rtx4090-1080p/`

Git tag: `streaming-performance-20261209-p0-canary`, commit `43177d6`.
Runtime release: `/opt/cloudgaming-windows-all-20261209T0005Z`, SHA-256 of
`SHA256SUMS`
`e567d309f589522b296aa4afbb8cf3bdd0f96c553d2b315845feb32c9d791174`.
Rollback: `/opt/cloudgaming-windows-all-20261208T1628Z`.

Targeted stream tests: `81` OK, `1` skipped. Current blockers are real Steam
authentication/EULA, physical input-to-photon measurement, codec comparison,
A→B→A hardware isolation, reconnect/TURN qualification, 19-session capacity and
fresh Pearl share receipts for the final release.

## Update `2026-12-08 16:50 UTC` — WGC 4 ms release reaches stable 60 FPS

The 16.666 ms WGC ceiling still coalesced occasional source intervals that
were slightly shorter than one 60 Hz frame. Lowering
`IGraphicsCaptureSession5::MinUpdateInterval` to 4 ms removed that
coalescing. On the same Rig 3 RTX 5080 slot and with the same direct H.264
UDP path, decoded FPS changed from `55.594/58.337` P50/P95 to
`60.245/60.498` P50/P95.

The reviewed plugin is now:

```text
guest/windows/assets/gstd3d11-wgc-1.28.9-4ms.dll
SHA-256 13c9ada5fec2d8ad2f17adba3f6a1c3de047aa703ea8ef3d21b410b86eed8dc9
```

The stock `gstd3d11.dll` rollback remains:

```text
178489dbccb3e9dcc92db20875176dca1df71892a9b1787ab4342f0465250b96
```

Final representative release qualification at native `2560x1440`, H.264,
direct UDP:

| Rig / slot | FPS P50/P95/P99 | Loss / drop / freeze |
|---|---:|---:|
| Rig 1 `17` | `60.056 / 60.429 / 60.471` | `0 / 0 / 0` |
| Rig 2 `01` | `60.171 / 60.464 / 60.467` | `0 / 0 / 0` |
| Rig 3 `41` | `60.199 / 60.486 / 60.517` | `0 / 0 / 0` |
| Rig 4 `01` | `60.253 / 60.609 / 61.422` | `0 / 0 / 0` |

Release:

```text
/opt/cloudgaming-windows-all-20261208T1628Z
SHA256SUMS d757613269ac71b292294ee8edab545afcd5f86a8f8be00d0fdcdc4ec5c89c84
Git runtime commit da2a1e7b339150c12ad761078fb1e607fe8187b2
```

Evidence is under
`docs/evidence/qualification-1440p60-release-1628Z-20261208/`.

The worker now rechecks the `mining` phase every five seconds and certifies
the slot as durable `idle` only after `MINER_SHARE_ACCEPTED`; this check does
not block commercial capacity or game checkout.

The 1440p rollout is complete on all 19 GPUs: 4 × RTX 4080/4080 SUPER, 5 ×
RTX 4090 and 10 × RTX 5080. Every slot has a native 1440p browser report, a
fresh final heartbeat, the reviewed 4 ms plugin, successful cleanup and a
durable `idle` mining phase. The full per-slot table and explicit unmeasured
gates are in
`docs/evidence/qualification-1440p60-release-1628Z-20261208/FLEET_QUALIFICATION.md`.

No slot is promoted to the broader production `READY` state from heartbeat
alone. Browser presentation pacing remains `NOT_MEASURED` because the QA
Chromium build does not expose `requestVideoFrameCallback`. GTA gameplay,
physical owner-device testing and the A→B→A hardware isolation qualification
remain separate gates.

## Update `2026-12-08 13:10 UTC` — WGC 60 FPS root cause removed

The 30 FPS WGC ceiling was caused by DWM, not NAT, ICE, the VDD mode, NVENC,
WebRTC or the browser. `IGraphicsCaptureSession5` was present and
`MinUpdateInterval` returned `S_OK`, while an application-owned D3D11
swapchain still delivered exactly 30 updates/s. Setting
`DWMFRAMEINTERVAL=15` and restarting DWM raised the same capture path to a
stable 58-60 FPS.

The final path pins WGC to 16.666 ms, uses an application-owned D3D11
flip-model swapchain, sets both DWM registry paths, and reloads DWM after VDD
attachment and portable-profile logon. The reviewed LGPL GStreamer plugin is
installed with an exact SHA-256 check and a stock rollback DLL.

End-to-end browser qualification on Rig 2 RTX 4090:

| Metric | Result |
|---|---:|
| Session | `2e2cb7bd-bdec-413b-9a1c-dca15378c7fc` |
| Resolution | native `2560x1440` |
| Codec / transport | H.264 / direct UDP |
| Decoded FPS P50/P95 | `58.394 / 60.030` |
| Bitrate P50/P95 | `11.286 / 11.892 Mbps` |
| Decode P50/P95 | `6.496 / 6.831 ms` |
| RTT P50/P95 | `1 / 3 ms` |
| Packet loss / freeze count | `0% / 0` |

This is a dynamic synthetic scene, not GTA gameplay. Request-to-first-frame
was `57.595 s` and includes QA worker setup; it is not a warm-start metric.
Browser presentation pacing is unavailable because `requestVideoFrameCallback`
did not produce presentation callbacks.

Evidence:

```text
docs/evidence/qualification-1440p60-rig2-wgc-lifecycle-20261208T1503Z/
```

The existing direct-source evidence remains useful as a transport and codec
probe but does not qualify WGC. The next gate is the 19-slot rolling rollout:
each slot must show native 1440p, decoded browser frames, cleanup and a fresh
accepted Pearl share before it is marked qualified.

## Update `2026-12-08 05:10 UTC` — direct 1440p canary qualified; gameplay pending EULA

Direct external WebRTC is now functional on the isolated Rig 2 RTX 4090
canary. Two consecutive Chrome sessions on the MacBook selected UDP
`srflx/srflx`, reached `connected`, received nonzero DNAT traffic and decoded
native H.264 at `2560x1440`. Tailscale transported only the Chrome DevTools
control connection, not media.

The regression was permission ordering. Earlier browser ICE checks created a
conntrack entry before the sender installed `browser_ip`, so later DNAT never
ran even after the SDP answer was accepted. The sender now authorizes the
authenticated public IPv4 as soon as it publishes/polls its offer, before the
browser can send checks.

Latest 120-second evidence session:

```text
a8636203-f2d3-41be-911e-1572ca13ff81
```

Final browser measurement:

| Metric | Result |
|---|---:|
| Resolution | `2560x1440` |
| Codec | H.264 |
| Transport | UDP `srflx/srflx` |
| RTT P50/P95 | `17 / 92 ms` |
| Decode P50/P95 | `3.828 / 4.294 ms` |
| Packet loss | `0%` |
| Dropped frames, final sample | `0` |
| Presentation interval P50/P95/P99 | `51.7 / 151.4 / 182.6 ms` |
| Warm preparation | `47.57 s` |
| Cleanup | `33.64 s` |

The presentation and FPS values are for the static official EULA surface, not
gameplay. The EULA had a visible moving pointer and enabled legal controls;
terms were not accepted. Actual GTA gameplay FPS, capture/encode latency,
input-to-display latency, 60 FPS frame pacing and reconnect remain unmeasured.

Evidence:

```text
docs/evidence/vdd-1440p-direct-pacing-20261208T0502Z/
```

Active canary release:

```text
/opt/cloudgaming-windows-all-20261208T0450Z
SHA256SUMS SHA-256:
0b3da864a0e5a0cfbf3617fc3a85ad40b3b431ab83413912e73bec5e135c5a31
```

The release includes:

- early browser IPv4 ICE authorization;
- a bounded, diagnostic NVMe retirement window;
- reuse of the verified disposable GTA prewarm overlay for the first lease.

The previous prewarm mounted the library, installed prerequisites, then failed
forever while trying to remove an in-use NVMe device. Keeping the disposable
overlay attached for the first lease removes that invalid detach and preserves
the prewarm benefit.

The stable 1080p production path, commercial site, prices, Founder Pack,
billing and balances were not changed. No rollout to the other 18 GPUs was
performed.

At the final mining check the miner process was running at 100% GPU
utilization, but `MINER_SHARE_PENDING` was still returned. Do not describe the
mining return as fully qualified until a fresh accepted share is observed.

Rollback/stop for the isolated canary:

```bash
sudo systemctl stop pcg-v2-warm82-vdd-canary.service
```

See `docs/STREAMING_PERFORMANCE_20261207.md` for the detailed before/after
table, remaining blockers and personal test procedure.

## Update `2026-12-07 21:08 UTC` — external EULA verified; 1440p still blocked

External browser streaming is now proven on Rig 2 RTX 4090. Session
`6a16fbec-48c7-4748-bbe4-d7282b847194` selected direct UDP (`host/prflx`),
decoded H.264 at 1920x1080, reported 2,187 decoded frames with zero packet loss
and zero dropped frames at the sampling point, and exposed both input data
channels as open. The official Steam/Rockstar EULA was visible with a cursor
and actionable `Acceptă`/`Anulează` buttons. The legal EULA was not accepted.

Evidence:
`docs/evidence/cloudgaming-steam-eula-20261207.png`.

The active customer release is again the stable
`/opt/cloudgaming-windows-all-20261207T1825Z`. The VDD-capable code remains in
the branch and has dedicated tests, but it is not active on customer workers.

VDD 26.12.3.103 was installed successfully in an isolated canary and enumerated
native 2560x1440@60 with Authenticode verification. Two Windows transition
failures block qualification: fast user switching with the IDD active loses
QGA, and boot-time portable-profile login remains on LogonUI. Titan is therefore
the active display; no upscaled output is represented as 1440p.

See `docs/STREAMING_PERFORMANCE_20261207.md` for the measured comparison,
remaining blockers, rollback and personal test procedure.

## Update `2026-12-07 18:15 UTC` — GTA streaming canary

Work is isolated on branch `streaming-performance-20261207` and the Rig 2
RTX 4090 canary. The full commercial site, billing, Founder Pack, pricing and
catalog authorization were not modified.

GTA V Enhanced now reaches its official Steam EULA window. The complete
platform waterfall was instrumented and the warm lease was reduced to
`49.13–55.76 s` in the successful preparation samples. The mount defect was
fixed with a disposable QCOW2 overlay, online NTFS enumeration, first-launch
manifest initialization, Rockstar `/s /f`, and signed Steam/Rockstar pin
completion.

The auth WebRTC offer is generated and an answer is accepted, but no connected
media path/first decoded frame was obtained in the final external test. The
latest evidence is `host=12`, `srflx=3`, `answer=true`, `connected=false`.
The direct and forced-relay paths both need network diagnosis before gameplay
qualification. Do not promote this canary.

Deployed canary release:
`/opt/cloudgaming-windows-all-20261207T1825Z`, `SHA256SUMS` SHA-256
`ee0aed6f6e887ca11d7ff168277f65866a57a9d51efc370a28651514f92bc8e4`.
Git tag: `streaming-performance-20261207-canary`.

VDD 26.12.3 was downloaded and hash/license-reviewed but is not installed.
Titan remains the active display and rollback path.

See `docs/STREAMING_PERFORMANCE_20261207.md` for measurements, rollback and the
personal test procedure.

Data: `2026-12-05 12:40 UTC`. Scop: serviciu comercial de cloud gaming în
browser, Windows 11 Pro pe KVM/VFIO, fără pilot/beta. Nu există încă aprobare GO.

## Update `2026-12-07 13:20 UTC` — Warframe onboarding and cleanup recovery

A real customer Warframe onboarding completed through the production browser
surface. The user created a new Digital Extremes account in the official
Warframe UI, completed Steam login, reached the real game, and confirmed that
the cursor, mouse and buttons worked. The signed `Warframe.x64.exe` process was
captured as `Warframe`, at 1920x1080 with audio and input connected, zero lost
packets and no dropped packets. Warframe remains `AUTHENTICATION_REQUIRED`
until the gameplay, persistence, isolation and cleanup matrix is complete.

The normal dashboard stop path exposed two cleanup races rather than a game
fault. `WindowsSender.stop()` could inherit an empty/transient QGA response and
fail before closing the game, while `set_portable_steam(enabled=False)` could
receive an empty receipt immediately after the console switch. Both paths are
now retried with fresh, idempotent QGA transactions and longer handshake
timeouts. The portable Steam flag is cleared before switching the console back
to the idle account. Cleanup still verifies process path, owner SID and the
signed Valve Steam binary; no security check or UAC setting was weakened.

Relevant runtime commits:

```text
bc66d3b fix: show cursor during Warframe UI
dce3469 fix: make warm session cleanup recover from transient guest timeouts
18dbe13 fix: retry empty sender cleanup receipts
```

The code-only release is
`/opt/cloudgaming-windows-all-20261207T1320Z`, with `SHA256SUMS` SHA-256
`1a8d550727ce0cb94d4798ce4f352b9ad996597b128ff0427a6f5d23c36e91d8`.
It is verified on all four rigs and contains no game-image change. The
strictly sequential 19-slot worker rollout is in progress; do not treat a
heartbeat as proof of this release until that slot has restarted.

## Update `2026-12-07 10:43 UTC` — validated publisher relay and input

Overwatch passed an end-to-end relay test through the production player:
1920x1080 video and Opus audio decoded, 447 frames in 5.44 seconds of WebRTC
video, zero lost packets and zero dropped frames, 59.88 effective FPS, 45 ms RTT,
P95/P99 presentation spacing 33.4/50 ms, and 15.96 ms input-to-next-displayed
frame. The session reached `READY` with `observed_frame=true`.

Two client defects were found during that test. The browser player discarded
every TURN `relay` candidate because its answer validator only admitted direct
`host`/`srflx` candidates, and the publisher onboarding entry did not force the
already-supported relay transport. Relay mode now admits only the reviewed TURN
host and relay-port range, publisher onboarding opens relay directly, and a
direct first-frame timeout falls back to relay automatically.

The authentication cursor failure was separate. Windows input dropped absolute
pointer samples unless the customer window was already foreground; only clicks
requested focus. Any validated pointer movement during `auth` now first focuses
the signed customer window and then injects the absolute position.

## Update `2026-12-07 08:14 UTC` — one-click publisher login surface

The Overwatch session exposed a product-flow defect rather than only a game
bug. During startup, the worker treated the generic Steam library as an
authentication surface, so the customer saw Steam while Overwatch initialized.
Capture pins now admit Steam only for the real `Sign in to Steam` dialog. The
library page is never streamed as a publisher login.

Overwatch then still failed to create its own window. Its official log provided
the exact cause:

```text
No usable outputs for adapter NVIDIA GeForce RTX 5080.
Selected Display:
```

The previously launched `DisplayControl.exe connect` helper was bounded by the
worker's QGA command and disappeared after warm-seat setup. The approved Titan
Virtual Display therefore stayed disconnected at game launch. The worker now
installs and starts the SYSTEM scheduled task `PersistentVirtualDisplay`; its
reviewed helper validates the controller hash and maintains the 1920x1080 at
60 Hz monitor connection for the lifetime of the VM. The worker requires both
`Monitor: connected` and the exact display mode before reporting readiness.

Canary `warm-rig3-41` confirmed the sequence on runtime release
`/opt/cloudgaming-windows-all-20261207T0800Z`, whose `SHA256SUMS` SHA-256 is
`a7e1516c8ecc43ee09b5cfcc0291628b674af60b262d427881a93e9b41c6ee60`:

- no generic Steam window was selected;
- Overwatch created a stable window;
- the actual capture showed the official
  `A BATTLE.NET ACCOUNT IS REQUIRED TO PLAY OVERWATCH` screen with QR login,
  browser-link code and `OPEN BROWSER`;
- the GOLDEN sender captured the Overwatch window and published a
  `host+srflx` WebRTC offer;
- the session cleanup completed in 34.45 seconds and Pearl returned.

The first customer retry exposed one remaining transport defect. GStreamer was
allowed to choose any port in the broad rig range and selected UDP `52969` on
Rig 3 slot 41, while the router forwards the slot's exact media port `52001`.
STUN succeeded and the offer had `srflx`, but no browser check could reach the
VM. The worker now pins `IceMinPort` and `IceMaxPort` to
`slot.media_port`, the same reviewed port used by the egress policy and router
mapping. This is runtime release
`/opt/cloudgaming-windows-all-20261207T0825Z`, `SHA256SUMS` SHA-256
`4810d9cfb242798c4fb91d1bb21376eb6bcd487f53b80ee5c17321770e43a5da`.

The next retry pinned the correct port, but packet capture showed the browser's
STUN checks arriving at the rig host and stopping there. The dynamic
`browser_udp` set authorized the peer but only implemented source NAT and
reply filtering; it lacked the destination NAT needed for the first inbound
ICE check. `SteamEgress` now installs a slot-specific `media_ingress` chain
that DNATs packets only when both the source IPv4 and source UDP port match the
browser endpoint accepted from the answer SDP. No range or arbitrary public
source is admitted. Runtime release
`/opt/cloudgaming-windows-all-20261207T0900Z` contains this correction and has
`SHA256SUMS` SHA-256
`583091296355aa22bc414b420a6b9d1775d540b3b2fb76ffef683a4de215f011`.

The authenticated library copy now explains that pressing
`Pornește autentificarea` starts the game and surfaces the official publisher
dialog automatically. The separate publisher-site button remains only as an
optional fallback; customers do not need to open it first.

## Update `2026-12-07 07:33 UTC` — Rig 4 public ICE and publisher onboarding

The Overwatch onboarding session on Rig 4 reached the official Battle.net
window, but the browser remained on `preparing connection`. The real cause was
not the reservation, Windows, Steam, Battle.net or the WebRTC sender. The
guest's STUN request reached Hostinger from Rig 4's public address
`86.124.100.50`, but the `pcg_gta_pilot_stun` input policy only admitted
`86.125.131.3`. The firewall consequently dropped every request before coturn
could return a public mapped candidate. The browser saw only private `host`
candidates and its UDP checks could not succeed.

Adding exactly Rig 4's public address to the STUN allowlist produced
`host+srflx` offers immediately. The live session then negotiated direct UDP
`srflx/srflx`, DTLS connected, input became ready, video decoded at
1920x1080, packet loss remained zero, and sampled RTC RTT was 17-71 ms.

The allowlist is now persistent through
`cloudgaming-public-stun-allowlist.service`. Its root-owned input is
`/etc/cloudgaming-stun/allowed-clients`, currently containing only the shared
Rig 1/2/3 egress `86.125.131.3` and Rig 4 egress `86.124.100.50`. The
reproducible source is `deploy/cloudgaming-stun/allowed-clients`,
`deploy/systemd/cloudgaming-public-stun-allowlist.service` and
`scripts/provision-public-stun-allowlist.sh`. Restarting the unit is
idempotent and applies the flush/add batch atomically. STUN remains closed to
every other source.

## Update `2026-12-07 07:18 UTC` — publisher onboarding test links

The control plane now exposes a general publisher-account onboarding card for
Overwatch 2 and Warframe. It links only to the official Battle.net and
Warframe registration pages, puts email/CAPTCHA/2FA in the publisher's own
origin, and never sends passwords to CloudGaming.ro. After registration the
customer returns to the existing session, where the official Windows client
performs login and the window observer automatically promotes the media
generation from `auth` to `game`.

`session_invites` adds one-time, expiring launch links. The secret is carried
in the URL fragment, removed from browser history before the request, stored
only as SHA-256 in PostgreSQL, and consumed atomically. The invite page then
starts the normal session from the customer's own browser so the IPv4 proof
and WebRTC UDP path belong to the customer's network rather than the QA
gateway.

Two temporary owner links were generated for manual publisher registration,
each valid for six hours and one use: Overwatch 2 on Rig 4/41 and Warframe on
Rig 4/42, duration 10,800 seconds. The links are intentionally not stored in
this document. The control-plane commit is `b8d8547`.

## Update `2026-12-06 21:45 UTC` — Dota Rig 1 and input/firewall fixes

Rig 1 `warm-rig1-17` completed a real Dota 2 qualification in session
`e96eac4f-4d0e-498a-bc3d-700a9827a9dd`. The browser received a live 1920x1080
capture, entered a 5v5 match, confirmed a moving gameplay clock through 4:33,
and delivered a verified right-click movement command to the signed
`dota2.exe`. Cleanup completed in 29.39 seconds; the session settled as
`COMPLETED`, and the slot returned to `idle` and then `mining` with
`MINER_SHARE_ACCEPTED` at revision 3.

The failed menu clicks were not a window-focus failure. The Windows input
client accepted absolute coordinates only in the authentication or CS2 paths,
so every non-CS2 game-phase click discarded its coordinates. The current code
accepts validated absolute coordinates for every reviewed catalog game while
retaining foreground, process-path, owner-SID and signed-window checks.

Rig 3 `warm-rig3-01` also completed a real Dota qualification in session
`89a7d65a-3e82-40c8-916c-b2a72dc59e87`. The capture reached a live 5v5 match,
the gameplay clock passed 4:52, and a verified right-click moved the
`pcg-client`-owned `dota2.exe` character. Final WebRTC telemetry reported
1920x1080, 8,210 decoded frames, zero dropped frames, zero lost packets and
30 ms RTT. Cleanup took 44.97 seconds and the session settled as `COMPLETED`.

The remaining Rig 3 input blocker was exact:
`C:\Windows\System32\PickerHost.Exe FirewallNotificationDialogServer`
occupied the interactive foreground and hid the Dota window from QAPilot.
Windows Firewall operational event 2097 showed that the prompt created
`TCP/UDP Query User ... powershell.exe` block rules. QAPilot itself is hosted
by the trusted PowerShell executable, so its reviewed ICE traffic generated
the prompt. The fixed provisioning removes only those prompt-generated
PowerShell blocks, installs program- and port-scoped inbound TCP/UDP rules
for ports 50000-52999, validates the protected PowerShell path, and stops only
the firewall notification PickerHost. It does not disable UAC, grant customer
admin rights or broaden the rule beyond the reviewed QAPilot process and ICE
range. After this cleanup, browser DataChannel clicks at validated absolute
positions operated the real Dota menu.

Dota now has permanent, program-scoped Windows firewall provisioning in
`Prepare-GameFirewall.ps1`. It validates the Valve Authenticode signer and
creates only the four TCP/UDP rules for the reviewed `dota2.exe`; it does not
disable UAC or grant the customer administrator rights. The launcher invokes
it as SYSTEM before a limited-user session.

Portable-profile replication now retries rsync exit code 24 a bounded number
of times. That exit is expected when the authority atomically promotes a new
profile while another rig is pulling the previous revision. The previous
behavior failed a valid Rig 3 Dota reservation because `profile.qcow2`
vanished between rsync's scan and transfer. The 771 GB combined game image is
not involved in this retry.

The previous code-only runtime was
`/opt/cloudgaming-windows-all-20261206T2035Z` with `SHA256SUMS` SHA-256
`e54f5047dc3f27be3adf664fc1e8b81bb6977dc5b241d229222dc27d9dfc8817`.
The input, Dota-firewall and profile retry changes above require a new
code-only release and one-at-a-time worker rollout; that release is recorded
below.

The replacement code-only runtime
`/opt/cloudgaming-windows-all-20261206T2225Z` has `SHA256SUMS` SHA-256
`7b2c49b064b1baf6a21084ee298ce4bb3ec5145f49b19c12b0be84b647367f01`.
It is root-owned, non-group/world-writable, copied and hash-verified on all
four rigs. The rollout of the 19 workers against this release is sequential;
no game image was retransmitted.

The sequential rollout completed at `2026-12-07 01:40 UTC`. All 19 slot
services are active, all 19 slots are `idle`, all advertise the same 11 AppIDs,
all have a heartbeat no older than 30 seconds and zero non-terminal game
sessions remain. Each slot independently reached
`MINER_SHARE_ACCEPTED` during the rollout. One pre-existing Rig 1 DirectX
installer timeout was not hidden: the slot was restarted alone, the installed
prerequisite files were verified, and the retry completed. Rig 3 `81` also
required a longer, non-failing wait for its first accepted share; it was not
restarted and the share was subsequently accepted.

The final performance release is
`/opt/cloudgaming-windows-all-20261207T0320Z`, with `SHA256SUMS` SHA-256
`35518e1d4765249295259c95244507f310585a253e3c4317a53d25adf8ddbb4d`.
It is verified on all four hosts. All 19 workers were rolled to it
sequentially after the performance changes; the final rollout returned
`FLEET_HEALTHY`, with 19/19 idle, fresh, uniform AppID sets and accepted
mining shares. No active game sessions remained.

Dota 2 is the only new title marked `READY`, after real gameplay passed on all
four rigs. Its catalog row remains `commercial_authorized=false`, so the
fail-closed public page does not publish it before commercial authorization.
Overwatch 2 and Warframe remain `AUTHENTICATION_REQUIRED`; PUBG and War
Thunder remain `TESTING`.

Performance work remains deliberately separate from this infrastructure
commit. The current Windows display is the signed Titan Virtual Display
`0.1.1.0`, whose binary identifies itself as `Virtual Display 1080p` and only
exposes 1920x1080 at 60 Hz. The existing WebRTC code has a 2560x1440 path, but
true 1440p requires replacing this display driver or its output capability;
upscaling the current 1080p surface is not accepted as 1440p qualification.

### Performance measurements and optimizations

The warm Dota preparation path was traced rather than inferred. Before the
optimization, the measured warm lease was 83.20 seconds
(`profile=6.36s console=12.51s guest=61.78s`), and repeated sends of the
unmodified 250 MB Microsoft redistributable bundle consumed about 31 seconds
before the actual PowerShell mount transaction. The mount transaction itself
was only 16.4 seconds:

```json
{"steam-stop":0.77,"drive-ready":4.56,"files-visible":4.57,
 "executable-hash":4.83,"prerequisites":4.97,"anti-cheat":4.97,
 "firewall":16.12,"capture-pins":16.39,"steam-library":16.40}
```

The stable Windows prerequisite marker is now trusted for both SYSTEM
provisioning and the limited pre-launch path, and the bootstrap records a
protected redistributable-bundle identity after validating all signed files.
Repeated workers no longer read/copy 250 MB or re-run DISM on every Play-now.
Measured warm-lease preparation dropped to 65.43 seconds on the first session
after a worker restart and 59.54 seconds on the following session. The
request-to-ready range dropped from 227.91–233.67 seconds to 177.37–199.35
seconds in the same external Hostinger/Dota path. Game startup and WebRTC ICE
still contribute most of the remaining variance.

The live Dota samples measured RTT 28–42 ms, zero lost packets, zero dropped
video frames and browser input-to-next-displayed-frame upper bounds of
30.9–63.7 ms. These are frame-callback measurements, not photodiode or
physical input-to-photon measurements.

A signed 1440p path is technically available. The official Virtual Display
Driver 26.12.3 x64 package has SHA-256
`9238068c6288e05445381e7bfb111d71e1a554d44f5f9293d5156d181c83c066`;
its catalog and DLL Authenticode signatures validate as SignPath Foundation,
and its settings enumerate 2560x1440 at 60 Hz. It has only been inspected in
an isolated guest. It is not installed or READY: replacing Titan VDS requires
a protected driver provisioning/rollback path, a 1440p NVENC capture profile,
and real per-game performance qualification. The 1080p production path
remains unchanged.

## Update `2026-12-06 17:05 UTC` — final runtime and War Thunder blocker

Authentication is now handled as an official-window browser flow rather than
as a backend credential flow. `Get-CustomerStreamWindow.ps1` exposes the
signed Overwatch and Warframe client windows during the `auth` phase, and the
player forwards pointer, keyboard and MFA input through its existing
CloudGaming DataChannel. The flow never receives the user's password on the
controller. The selected Windows profile volume retains the publisher session
where the publisher permits persistence. Overwatch and Warframe remain
`AUTHENTICATION_REQUIRED` until the user's real login is followed by a
qualified gameplay session.

The public catalogue now uses `catalog_titles` with the states `INSTALLED`,
`AUTHENTICATION_REQUIRED`, `TESTING`, `READY` and `INCOMPATIBLE`. Landing-page
availability is fail-closed: only `READY` rows with
`commercial_authorized=true` are rendered. Internal authenticated library
responses expose the state and free-to-play marker so the UI can guide the
customer without claiming an unqualified title is ready. The migration is
`private-cloud-gaming/migrations/catalog-titles.sql`.

Rig 4 is fully recovered. All five slots now report `idle`, the complete
11-AppID set and a fresh `MINER_SHARE_ACCEPTED`, including `warm-rig4-c1`.
The canonical combined library remains
`steam-library-20261206-9games.qcow2` with SHA-256
`59d668d8e959feed3f931f49a0e5a761f28df8b822488f68902f0a2f1fdf9b80`.
The Warframe delta remains SHA-256
`af4efeb86ded345271b46440aac002199fe36ad209f57a2e71d3c21cc2a0e954`.

The current Windows host runtime is
`/opt/cloudgaming-windows-all-20261206T1855Z`, verified on Rig 1, Rig 2,
Rig 3 and Rig 4 through
`/opt/cloudgaming-windows-all-current`. Its `SHA256SUMS` SHA-256 is
`b41f325294b76e51ecce4a6574e5bb83cd4035e73fc09c36e84bf6d014df90be`.
This was a code-only update; the 771 GB game-library image was not retransmitted.
It pins the BattlEye service start immediately before Steam dispatch and adds
a signed Jun2010 CAB fallback for the two `d3dx9_43.dll` files. UAC remains
enabled and customer accounts remain non-administrative.

The runtime also arms the enrolled idle account through the LSA secret when
Windows returns `session-N-token-error-1008`, reboots the permanent guest once,
and verifies the resulting console token before allowing the slot to become
idle. Rig 1 `b3` was recovered from the original `session-1-token-error-1008`
state to `session-1-verified`; the profile was `C:\Users\pcg-idle`, loaded, with
`Registry::HKEY_USERS\<idle SID>` present.

A fresh War Thunder launch on Rig 3 then showed `BEService.exe` running as
LocalSystem, plus `beac_wt_mlauncher.exe` and `aces_BE.exe` in the limited
session. The signed `win64\aces.exe` remained present and Authenticode-valid,
but BattlEye never launched it; no game window or gameplay frame appeared
after more than two minutes. This is not a READY result. The session was
stopped and cleanup completed in 43.29 seconds. Profile synchronization then
settled the session as `FAILED`; Rig 3 `warm-rig3-42` returned to `idle` with
all 11 apps and `MINER_SHARE_ACCEPTED`.

Final state at `2026-12-06 17:08 UTC`: all 19 catalog slots are `idle`, fresh,
and advertise all 11 AppIDs (Rig 1 4/4, Rig 2 5/5, Rig 3 5/5, Rig 4 5/5).
All 19 slot services are running. No game session is active. Free space is
625.6 GiB on Rig 1, 378.6 GiB on Rig 2, 490.3 GiB on Rig 3 and 535.2 GiB on
Rig 4. The fully bound GPUs cannot be sampled with host `nvidia-smi`; guest
temperature sampling remains part of the final release audit.

The fresh-profile recovery path was completed on Rig 4 `warm-rig4-41`.
The exact Windows failure was interactive logon event 4625 with status
`0xC000006D` and sub-status `0xC000006A` (wrong password): the idle account was
created, but `EnrollmentOnly` stored only the portable secret and did not store
the LSA `DefaultPassword` used by Winlogon. The runtime now stores that secret
before arming autologon. After the controlled recovery reboot, Windows
reported `session-1-verified`, `PCG-WIN11PRO\pcg-idle` owned the console and
the profile `C:\Users\pcg-idle` was loaded with status 0. The slot returned to
idle and began a fresh Pearl attempt.

No UAC prompt or administrator customer session was observed. The unresolved
qualification gates remain Battle.net association, Warframe account login,
PUBG's standard-user BattlEye/admin block, War Thunder's stalled BattlEye
handshake, `session-4-token-error-1008`, A→B→A isolation/persistence and
Defender provenance review.

## Update `2026-12-06 15:00 UTC` — Overwatch and Rig 4 recovery

Overwatch's real failure was isolated to two controls. Host egress omitted
Blizzard TCP authentication ports, leaving `35.234.166.48:1119` in `SynSent`,
and Windows generated an app-wide inbound firewall prompt for `Overwatch.exe`.
The evented runtime now allows Blizzard TCP 1119/3724/6113 inside the existing
default-deny policy and provisions signed, program-scoped Windows firewall
rules as SYSTEM. A real Steam launch then reached the Battle.net QR login
screen without UAC or firewall prompts. The remaining Overwatch blocker is
account authentication: the Steam persona has no associated Battle.net
account. No gameplay frame was reached, so Overwatch is not READY.

Rig 4 returned on Tailscale. Its `0000:42:00.0` GPU had fallen off the PCI bus
after failed FLR attempts; worker restarts could not restore it. All five VM
services were stopped, QEMU exited, the filesystem was synced, and the Tyan BMC
performed a controlled power cycle. All five RTX 5080 devices returned to the
host and were visible through `nvidia-smi`. The existing 738,270,859,264-byte
combined-library `.partial` transfer was preserved and is being resumed with
prefix verification rather than restarted from zero.

The online runtime release is
`/opt/cloudgaming-windows-all-20261206T1513Z`; its `SHA256SUMS` hash is
`51cfc2ef170a0d0152eb2b4ae9a30531e64d182ed88e9646d695f5e4a56ddddb`.
Rig 1, Rig 2, Rig 3 and Rig 4 have the same verified release directory. Rig 1,
Rig 2 and Rig 3 are fully rolled to 11 advertised titles. Rig 4 workers remain
temporarily stopped while the combined image is completed and its slot configs
are switched away from duplicated per-game images.

PUBG reached Steam's `RunningInstallScript` stage and caused `consent.exe`:
the signed BattlEye service was installed but stopped (`ExitCode=1077`, never
started). The latest runtime starts and validates `BEService` as SYSTEM before
the limited Steam session. This is not an anti-cheat bypass. A fresh PUBG
launch after the runtime rollout is still required.

## Update `2026-12-06 12:50 UTC` — five-game rollout

The canonical image is
`/var/lib/pcg-windows-catalog/assets/steam-library-20261206-9games.qcow2`
with SHA-256
`59d668d8e959feed3f931f49a0e5a761f28df8b822488f68902f0a2f1fdf9b80`.
It is physically 771,660,709,888 bytes, passes `qemu-img check`, and the same
hash plus sidecar has been verified on Rig 1 and Rig 3. Rig 2 is the canonical
source. Rig 4 remains offline; its LAN address answers ICMP but SSH is refused,
and Tailscale has been offline since 10:50 UTC.

The runtime candidate is
`/opt/cloudgaming-windows-all-20261206T1249Z`; its `SHA256SUMS` hash is
`c53197bfef35acb57f857ade69b9af01999ab7e29dd302c6224f439c8c8fdac2`.
It is present and verified on Rig 1, Rig 2 and Rig 3. Running workers are moved
to it one slot per host at a time; do not interpret a fresh heartbeat with six
apps as an updated slot. An updated slot advertises all 11 AppIDs.

The five installs, builds, file counts and executable hashes remain the values
in `docs/LIBRARY_METADATA_20261205.json` (SHA-256
`bba93841179e77e9eef437e0c4b13e95cb6159223be324d98cfa40bd25088eca`).
All online slot configurations now reference the canonical image; backups from
before this change are under
`/var/lib/pcg-windows-catalog/rollback/20261206-pre-9games/`.

Steam UAC is fixed at the common redistributable layer. The exact trigger was
`SteamService.exe /installscript ...\Steamworks Shared\runasadmin.vdf 570`.
The provisioning now installs signed VC++ 2010 and 2015–2022 plus DirectX
Jun2010 as SYSTEM, verifies the real DLLs, and records the exact 2010/2022
markers in both registry views. The customer never receives administrator
rights and UAC is not disabled.

Warframe exposed a second, independent elevation trigger from
`Warframe\Tools\Launcher.exe`: its first run adds eight Windows Firewall
rules. The official signed launcher was run once as SYSTEM and created the
eight reviewed `Warframe Steam ...` rules. `Prepare-GameFirewall.ps1` now owns
this idempotent provisioning. The launcher itself is a pinned SHA-verified
auth surface so EULA, content update and PLAY remain visible to the customer.

PUBG and War Thunder use the publisher-supplied signed BattlEye installers.
`Prepare-GameAntiCheat.ps1` invokes them as SYSTEM after the game image is
mounted and validates the LocalSystem `BEService`. No anti-cheat mechanism is
modified or bypassed.

Dota 2 completed a real qualification on Rig 2: it entered a live 5v5 match,
was captured over external WebRTC at 1920×1080, decoded 18,399 frames in the
final telemetry sample, delivered Opus audio at 2 ms jitter with zero packet
loss, accepted mouse navigation and a right-click movement input, completed
cleanup in 42.47 seconds, and confirmed `MINER_SHARE_ACCEPTED`. Evidence and
the exact metrics are in `docs/FIVE_GAME_QUALIFICATION_20261206.md` and
`docs/evidence/`. It is qualified on Rig 2 only and must not be marked
fleet-wide READY.

Overwatch 2 launched `Overwatch.exe` under Steam but produced no approved game
window within the worker deadline; it is not READY. Warframe reached the
signed launcher, passed the firewall setup, started
`Warframe.x64.exe` in its silent content-preprocessor mode, but the worker
deadline expired before the final game window; it is not READY. PUBG and War
Thunder still require real online-match qualification without anti-cheat
changes. None of the five new titles is currently published as READY.

The `session-4-token-error-1008` blocker remains a real risk for fresh
portable-profile console logon. The canary demonstrated successful limited
console logon and a real Dota session, but it does not prove the original
session-4 failure path is fixed. Keep this as an explicit qualification gate.

Windows Defender briefly quarantined the reviewed Pearl executable after a
definition update. The exact file is now excluded by path and process only
after the host verifies SHA-256
`cb28b6da97fc762aa62c54ea876217e136dcd2f3278157a6ebf02f4dc7ecf086`; Defender
realtime protection remains enabled. Rig 2 `warmc2` subsequently returned
`MINER_SHARE_ACCEPTED`.

On Rig 1 and Rig 3, unreferenced per-game images duplicated by the canonical
combined image and obsolete `windows-client-26100.qcow2` were removed after
configuration and open-handle checks. Their SHA sidecars were retained.
Canonical and rollback images were not touched.

Final audit at `2026-12-06 13:02 UTC`:

- `windows_catalog_slots` contains 19 rows; all are `idle`. Rig 1, Rig 2 and
  Rig 3 are 4/4, 5/5 and 5/5 fresh. Rig 4 is 0/5 fresh and unreachable.
- Seven online slots are already rolled to the 11-AppID runtime; the remaining
  online slots have fresh six-AppID heartbeats and need the same rolling
  restart. No fleet-wide restart was performed.
- Rig 1 service state is 4/4 active, Rig 2 5/5 active, Rig 3 5/5 active.
  `/opt/cloudgaming-windows-all-current` on all three points to
  `20261206T1249Z`; `SHA256SUMS` is
  `c53197bfef35acb57f857ade69b9af01999ab7e29dd302c6224f439c8c8fdac2`.
- Free space is 401 GiB on Rig 2, 635 GiB on Rig 1 and 555 GiB on Rig 3.
  Host GPU temperatures cannot be sampled with host `nvidia-smi` while the
  GPUs are bound to VFIO; the active Rig 2 guest reported about 70.9 °C under
  mining.
- The public catalog code exposes 11 titles. The five new titles remain
  unpublished as READY because only Dota passed a real gameplay run, and that
  run was on Rig 2 only.
- Targeted Windows suites passed 43 tests with one environment skip. The full
  mixed suite had unrelated host-capacity/permission failures (root-owned
  marker, insufficient test free space) and one pre-existing VFIO assertion;
  no five-game launch suite is being reported as green.

## Starea esențială

- Toate cele **19/19 VM-uri** rulează golden-ul `Windows 11 Pro`, build
  `26300.9457`, pe backing-ul imuabil
  `windows-win11pro-26300.9457-242c709b.qcow2`.
- Cele 19 sloturi sunt `idle`, cu heartbeat proaspăt, catalogate corect ca
  `WINDOWS_LICENSE_INACTIVE`, ediția Professional, `LicenseStatus=5`,
  `GracePeriodRemaining=0`. Activarea comercială rămâne separată.
- Fiecare guest păstrează Windows-ul pornit cu contul limitat `pcg-idle`.
  Pearl rulează în guest cât timp nu există client; toate cele 19 sloturi au
  confirmat cel puțin un share `event=submit.ack accepted=true`.
- Ciclul hardware `miner → quiesce → resume → share` a trecut pe Rig 2
  `c2`: GPU-ul a coborât la 202 MiB înainte de eliberare, Pearl a repornit,
  iar un share nou a fost acceptat. Handoff-ul a revenit la `idle`.
- Canary-ul `warmc2` rulează din pachetul
  `/opt/cloudgaming-windows-all-20261205T1235Z`; celelalte sloturi păstrează
  procesele deja verificate până la un restart controlat, fără oprirea în masă
  a flotei.
- VM-ul temporar de descărcări rulează separat, fără GPU, cu Windows Pro și
  disc NTFS de 512 GiB montat ca `G:\SteamLibrary`. Sunt în descărcare
  Cyberpunk 2077, Hogwarts Legacy, RDR2 și GTA V Legacy.

## Decizii obligatorii ale fondatorului

- **2026-12-05 override:** Windows 11 Pro standard neactivat este operațional
  pentru implementare și testare. `LicenseStatus=5` și
  `GracePeriodRemaining=0` nu mai carantinează tehnic ediția Professional.
  Activarea și drepturile comerciale rămân separate, în responsabilitatea
  fondatorului. Dashboard-ul trebuie să afișeze starea reală, fără a pretinde
  că sistemele sunt licențiate.
- Carantina rămâne obligatorie pentru ediții Evaluation, licență ambiguă,
  probe indisponibile, defecțiuni hardware, securitate și erori operaționale.
- Toate GPU-urile sănătoase, inițial 19, sunt disponibile comercial.
- Nu există rezervă hardware permanentă și nu se aplică plafon artificial.
- Aprobarea manuală inițială a contului este singurul gate comercial permanent.
- După aprobare, utilizatorul are acces complet la funcționalitățile platformei.
- Rezervările sunt opționale; „Joacă acum” rămâne disponibil când există GPU.
- Sesiunile închise prematur fără vina utilizatorului primesc timpul taxat
  incorect restituit plus **60 minute bonus**.
- Nu se face soak testing artificial de 72 ore.
- Migrarea țintă este Windows 11 Pro standard, cu licențierea separată de
  starea tehnică. Nu se folosesc activatoare sau modificări de licențiere.
- Nu se fac achiziții, rambursări reale sau cheltuieli externe fără aprobare.
- Alertarea trebuie să fie exactă, debounced, deduplicată și fără emailuri
  repetate pentru restarturi planificate.

## Repository și cod live

- Runtime Windows: `/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2`
- Control plane: `/home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming`
- Cod Windows live pe riguri: `/opt/cloudgaming-windows-all-current`
- Pachet live: `/opt/cloudgaming-windows-all-20261205T1235Z`
- Noul pachet are `SHA256SUMS` verificat pe toate cele patru riguri;
  `windows_warm_seat.py` are SHA-256
  `de8fbd1c12b56cf71c538fd27098e2955c279d77591356ab53a4ee28ac095f2f`.
- PostgreSQL: `dbname=postgres host=/home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming/runtime/socket port=55432`

## Acces la riguri

Cheia privată de audit rămâne pe Rig 2:
`~/.ssh/pcg-rig-audit-ed25519`. Nu copia cheia în documentație.

| Rig | Hostname | Tailscale | SSH user |
|---|---|---|---|
| 1 | `paul-ioan-somesan-rig-ai-1` | `100.121.132.6` | `paul-ioan-somesan-rig-ai-1` |
| 2 | `paul-ioan-somesan-rig-ai-2` | local | `paul-ioan-somesan-rig-ai-2` |
| 3 | `paul-ioan-somesan-rig-ai-3` | `100.123.210.104` | `paul-ioan-somesan-rig-ai-3` |
| 4 | `paul-ioan-somesan-rig-ai-4` | `100.80.13.40` | `paul-ioan-somesan-rig-ai-4` |

Exemplu:

```bash
ssh -o BatchMode=yes -i ~/.ssh/pcg-rig-audit-ed25519 \
  paul-ioan-somesan-rig-ai-3@100.123.210.104 hostname
```

Hostinger: `root@31.97.46.227`, cheie locală
`~/.ssh/pcg-hostinger-edge-ed25519`. Nu există parole în acest document.

## Hardware și configurație

Rig 1: Intel i9-10980XE, 4 GPU-uri, UDP `50000–50999`:

- `0000:17`: `GPU-c4883078-f9cb-def5-46a3-559bfc229111`, RTX 4080.
- `0000:65`: `GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd`, RTX 4080 SUPER.
- `0000:b3`: `GPU-3dd0c76b-d954-4dc9-7b87-1b2384b322ae`, RTX 4080 SUPER.
- `0000:b4`: `GPU-efdf3787-4161-781d-77eb-2a325347a6bd`, RTX 4080 SUPER.

Rig 2: AMD EPYC 7402P, 5 GPU-uri RTX 4090, UDP `51000–51999`:

- `01`: `GPU-1ec8e934-9f53-ad06-d20c-20b151963b46`.
- `81`: `GPU-4d894d9b-859c-f833-0513-6f42e8c491be`.
- `82`: `GPU-26bda789-6e57-3c63-21b5-e09b564a35ca`.
- `c1`: `GPU-06177836-e3bb-94f3-4a27-93c4de292fe6`.
- `c2`: `GPU-95d7455c-26bc-cbc8-90e6-0c6f79355311`.

Rig 3: AMD EPYC 7402, 5 GPU-uri RTX 5080, UDP `52000–52999`:

- `01`: `GPU-15f5fa6c-2058-17c3-89f8-dc2075380927`.
- `41`: `GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d`.
- `42`: `GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f`.
- `81`: `GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03`.
- `c1`: `GPU-8939991c-0fdf-e964-83bb-0350e4382890`.

Rig 4: AMD EPYC 7402, 5 GPU-uri RTX 5080, rețea separată,
UDP `53000–53999`:

- `01`: `GPU-771d085f-6921-12e9-2f44-df31e78fdec8`.
- `41`: `GPU-56ecb253-e236-149b-015c-315783c66531`.
- `42`: `GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a`.
- `81`: `GPU-bb8fe53c-aa4c-5a3d-ffa6-0377b25d678c`.
- `c1`: `GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7`.

Toate VM-urile au 8 vCPU, 16 GiB RAM și disc virtual de 96 GiB. Serviciile
worker sunt `pcg-v2-windows-catalog@warm-rigN-<slot>.service`, respectiv
`warm01`, `warm81`, `warm82`, `warmc1`, `warmc2` pe Rig 2.

## Windows 11 Pro — integrat pe flotă

- ISO oficial Microsoft descărcat:
  `runtime/windows-media/windows11-pro-26h2-ro-ro.iso`
- Ediție: `Windows 11 Pro`, index 5, build `26300.9457`, limbă `ro-RO`.
- SHA-256 ISO:
  `f29eb5d997a7822ad8e7d6af2b9d23c9484ac86bdfd17f61cb287797cda66b13`.
- Golden: `runtime/win11pro-golden-20261205/windows.qcow2`, QCOW2 virtual
  96 GiB, 36 GiB alocați.
- Tooling și handoff: tag
  `production-hardening-20261205-r12-win11pro-golden`.
- SHA-256 imagine:
  `302a048cee63d85e751ff17bc858e80e7063f84107d0ed89d51a7895d92a889d`.
  `qemu-img check` nu a găsit erori.
- `Get-ItemProperty ... CurrentVersion` raportează `EditionID=Professional`,
  `DisplayVersion=26H2`, `CurrentBuild=26300`, `UBR=9457`. Eticheta legacy
  `ProductName=Windows 10 Pro` nu schimbă ediția.
- Licența este separată: `RETAIL`, `LicenseStatus=5`,
  `GracePeriodRemaining=0`. Golden-ul este tehnic Pro și operațional conform
  override-ului fondatorului; drepturile comerciale rămân neconfirmate până la
  activare.
- FirstBoot a instalat Steam, Sunshine, GStreamer, VC++ și a copiat pachetele
  aprobate. Markerul `windows-11-pro-bootstrap.ready` este prezent.
- NVIDIA `621.40` este instalat pe RTX 4090; `nvidia-smi` vede 24.564 MiB și
  driverul `621.40`. NVENC a codat 120 cadre 1080p în 8,97 s, iar
  `webrtcsink=true`. D3D11 și D3D12 au inițializat pe adaptorul NVIDIA.
- QGA, audio NVIDIA/HD Audio, tastatura și input-ul HID au fost verificate.
- Buildul folosește acum answer disk FAT32 cu MBR și un floppy separat pentru
  `Autounattend.xml`, deoarece WinPE enumera prea târziu discul USB. Cheia
  generică Microsoft selectează ediția Pro și nu activează licența.
- Answer media, fișierul host-side cu parola în clar, task-urile QA și
  fișierele de test au fost eliminate. Contul local `pcgbuild` rămâne în imagine
  până la pregătirea seat-ului comercial. Regenerarea answer media este
  reproductibilă cu `scripts/win11pro/build-answer-media.py`.

Golden-ul este configurat ca seat permanent pe toate cele 19 plăci, inclusiv
conturile workerului, profilul portabil, bibliotecile read-only, task-ul Pearl
și izolarea consolei. Pachetul curent a fost încărcat pe canary-ul `warmc2`.

## Rollback pregătit

Pe fiecare rig, imaginea veche este păstrată în:

```text
/var/lib/pcg-windows-catalog/rollback/20261205-pre-win11pro/
```

Copie și original au SHA-256:

```text
ab65dee00e275a41c563ae4882408105cc807a4214ad6aed19ef4baabca28310
```

Configurațiile workerilor și unitatea systemd sunt copiate în același
director. Nu șterge această copie până când Windows Pro nu este complet
calificat pe toate cele 19 sloturi.

## Alertare și monitorizare

- Control plane: tag `production-hardening-20261205-r6-control-plane`,
  commit `4fccc32`.
- Runtime de producție documentat: tag `production-hardening-20261205-r10`,
  commit `8ef87f2`.
- Tooling build Windows 11 Pro și handoff: tag
  `production-hardening-20261205-r11-handoff`.
- Alertarea are debounce/histerezis, corelare, dedup, reminder, recovery și
  `test_mode` pentru QA.
- Rollout-ul controlat a produs zero incidente false în fereastra de
  mentenanță; a existat un reminder legitim pentru licența invalidă.
- Hostinger rulează monitorul extern și timerul independent.
- Backup orar criptat GPG este activ; cheia privată rămâne pe Hostinger.
- Ultimul backup verificat: `20261205T090130Z`.

## Funcționalități comerciale existente

- Înregistrare, confirmare email, aprobare manuală, bulk approval și audit.
- Credite, ledger idempotent, facturare/reconciliere și compensații.
- Scheduler, rezervări, waitlist, coadă și capacitate dinamică.
- WebRTC direct, input, audio, fullscreen și Control+Shift+X.
- Profiluri Windows persistente, biblioteci GTA/CS2 și Save Vault.
- Alertare, dashboard, backup extern și recuperare după pană.

## Blocaje tehnice/comerciale

1. Toate VM-urile sunt Windows 11 Pro, dar nu au încă licențe activate.
   Activarea și drepturile de hosting comercial rămân responsabilitatea
   fondatorului.
2. Pachetul canary este încărcat pe `warmc2`; celelalte 18 procese rulează
   codul anterior până la un restart controlat, deși `current` indică deja
   noul release verificat.
3. Nu există încă teste gameplay/TURN/WAN complete pe toate cele 19 plăci.
4. A→B→A cu Steam/profil/salvare/token și AppLocker/Assigned Access trebuie
   validate pe Pro.
5. Drepturile Windows/NVIDIA/Steam/Rockstar/GTA/CS2/artwork nu sunt confirmate
   juridic.
6. Startup-ul măsurat anterior rămâne ~177 s până la primul cadru. Cleanup-ul
   a fost redus în cod prin timeout grațios 4 s și detach bibliotecă în paralel
   cu schimbarea consolei; nu există încă o remăsurare hardware pe Pro.
7. TURN sender URL a fost corectat la `timestamp%3Asession:credential`, dar
   forced-relay nu a fost validat hardware.
8. GPU-ul Rig 2 `4d894d9b…` a raportat 83,3 °C sub mining; monitorizare
   termică automată per guest rămâne de finalizat.

## Teste și benchmark-uri

- Control plane/alertare: **28 teste OK**.
- Runtime Windows țintit în această sesiune: **38 teste OK**, inclusiv
  cleanup, QEMU, storage, licență și relay QGA.
- Player browser: **15/15 OK**.
- `pip-audit`: fără vulnerabilități cunoscute în requirements.
- Golden Pro: Windows Setup, FirstBoot, QGA, NVIDIA, NVENC și D3D11/D3D12
  validate.
- Ultima probă streaming de producție validă rămâne H.264 1080p, Opus,
  ICE RTT ~32 ms, packet loss 0.
- Ultimul first frame GTA pe Enterprise a fost 177,2 s; cleanup-ul măsurat
  înainte de optimizările curente a fost 89–90 s.

## Următoarele acțiuni, în ordine

1. Confirmă și obține licența Windows 11 Pro potrivită pentru VM-uri comerciale.
2. Finalizează descărcările și importă cele patru jocuri în imagini Windows
   read-only, cu manifeste și hashuri verificate.
3. Rulează canary-ul Pro și remăsoară startup/cleanup,
   NVENC, input/audio și first frame.
4. Reîncarcă noul pachet pe celelalte 18 procese, un slot pe rând, fără a
   opri toată flota simultan; validează toate cele 19 după fiecare pas.
5. Reia WAN/TURN forced-relay, input-to-display și A→B→A pe Pro.
6. Menține backup-ul extern verificat după fiecare schimbare de infrastructură
   și finalizează blocajele comerciale/juridice.

## Referințe

- [Starea flotei](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/22_POST_ROLLOUT_FLEET_STATUS.md)
- [Reconcilierea alertelor](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/21_ALERT_RELIABILITY_RECONCILIATION.md)
- [Progres implementare](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/IMPLEMENTATION_PROGRESS.md)
- [Remote access și rollback](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/19_REMOTE_ACCESS_AND_POWER_RECOVERY.md)
- [Scor readiness](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/13_LAUNCH_READINESS_SCORECARD.md)
- [Backup/DR](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/08_RELIABILITY_AND_RECOVERY.md)
- [Legacy technical handoff](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/DEEPSEEK_HANDOFF.md)

