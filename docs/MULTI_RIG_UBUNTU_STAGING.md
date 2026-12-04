# Ubuntu multi-rig hardware validation

The staging runner reuses the same QEMU, per-session overlay, VFIO
journal, independent TAP and authenticated loopback gateway on all
four rigs. It checks the host name, GPU UUID, IOMMU membership,
per-GPU Pearl ownership, KVM and disk admission before detaching any
device. It takes the existing local launcher locks on Rig 2 and uses
maintenance with the legacy worker idle on remote rigs. VM processes
are started only for the duration of each pilot. Production scheduling
and billing are outside this runner.

## Hardware evidence, 2026-11-23

| Rig | Physical desktop concurrency | Renderer evidence | READY since QEMU |
| --- | --- | --- | --- |
| Rig 1 | 4 GPUs (one RTX 4080 and three RTX 4080 SUPER), 4 vCPU/16 GiB each, 64 GiB QCOW2 | Four NVENC streams and four separately authenticated Chrome players | 36.67–38.66 s |
| Rig 2 | 5 RTX 4090, 4 vCPU/16 GiB each, 40 GiB QCOW2 | Five NVENC streams and five separately authenticated Chrome players | 36.67–40.41 s |
| Rig 3 | 3 RTX 5080, 4 vCPU/16 GiB each, 32 GiB QCOW2 | Three NVENC streams at the private relay | 58.12–68.06 s |
| Rig 4 | 5 RTX 5080, 4 vCPU/16 GiB each | Five NVENC streams and five separately authenticated Chrome players | 41.86–55.85 s |

Rig 1 evidence is in `/var/tmp/p1-4ab1f6c08d40` and
`/tmp/pcg-scheduling-qa.uwLfHL/browser.json`. The four-GPU run included
the boot RTX 4080 SUPER at 65:00.0. The reviewed bridge, dummy console,
absence of an active framebuffer, scoped function-level reset and
SSH/Tailscale were verified. The ordinary boot-GPU denial remains the
default. Ending the first player took 5.32 s for QEMU exit and 0.06 s
for cleanup. The other three original WebSockets continued at 60 FPS.

Rig 2 evidence is in `/var/tmp/p2-e8ed37e9ee6d` and
`/tmp/pcg-scheduling-qa.NbnZiA/browser.json`. Closing the first browser
session took 5.43 s for QEMU exit and 0.09 s for cleanup. The four other
players retained their original WebSockets and reported 60–61 FPS.
All five GPU miners resumed accepted shares.

Rig 3 evidence is in `/var/tmp/p3-fa171086af30`. Cleanup of the first
VM took about 5.4 s. The two other guests kept the expected UUID and
returned fresh NVENC frames. The three tested GPUs returned to NVIDIA
and their miners resumed accepted shares. The two other miners were
untouched. A five-desktop trial with 32 GiB overlays is about 64 GiB
short of the conservative existing storage budget, excluding any
game disk growth. No capacity or reserve was overcommitted.

Recovery supports both existing NVIDIA CDI spec locations. On Rig 3
the shared spec is under `/etc/cdi`; the scopes for the three affected
containers were remapped to the live NVIDIA and DRM nodes. The worker
was restored without restarting Docker. When the kernel no longer
offers bus reset after rollback, the pilot reports that discrepancy
and verifies functional FLR before proceeding with NVIDIA and Pearl
verification.

Rig 4 results are recorded in [the Rig 4 hardware notes](RIG4_DUAL_VFIO_STAGING.md).
The scheduler regression suite and the staging suite ran against
an isolated PostgreSQL instance with the existing scheduling
migrations. A five-concurrent production claim path, audio, input,
gameplay and replacement while four other machines stream remain
separate acceptance criteria.

A second Rig 3 run verified all three desktop streams in authenticated
Chrome (`/var/tmp/p3-f27efbe2e74f` on the rig,
`/tmp/pcg-scheduling-qa.C7Ux55/browser.json` on the controller).
READY took 35.83–37.89 s. After the first VM was stopped from the
player, both survivors reported 60 FPS on the original sockets.
Fullscreen and reloading/reconnecting the authenticated player were
verified on a surviving session. The initial QEMU exit and network
cleanup took 5.48 s and 0.09 s respectively.

Total separately observed capacity across the four rigs is 17 Ubuntu
desktops with dedicated GPUs. This is a sum of per-rig tests. The
fleet-wide 19 concurrent-session target is still open. Rig 3's measured
32 GiB profile has a shortfall of approximately 64 GiB in the existing
disk admission policy before adding games.

Final qualified share evidence for the Rig 1 four-VM run was observed
for all four tested miners. Rig 3's authenticated run also finished
with accepted shares on all three tested miners. Rig 1 and Rig 3
production workers were restored. Rig 2's five tested miners also
resumed and the local worker service stayed in its original inactive
state. No staging QEMU processes or PCI assignments remained on
Rigs 1–3.

## Rig 2 repeat with 8 vCPU

On 2026-11-23, four isolated Ubuntu VMs ran simultaneously on Rig 2.
QMP confirmed 8 vCPU and 16 GiB RAM in each guest, each with a 32 GiB
logical system disk. The browser seeds used private vsock/WebSocket
relay and loopback HTTPS. All four NVIDIA UUIDs matched their assigned
cards, with NVENC video verified 36.56–40.61 seconds after QEMU start.

Four independent Chrome contexts connected as distinct QA accounts.
Requests for another player's ticket returned HTTP 404. Stopping the
first VM from its player took 5.42 seconds to exit QEMU and 0.09 seconds
to clean its session resources. The other three sockets stayed
connected at 60 FPS. A surviving player also passed fullscreen and
reconnect checks. Logs are in `/var/tmp/pcg-rig2-staging-browser.log`,
`/var/tmp/p2-53f7dfd0d535`, and
`/tmp/pcg-scheduling-qa.V9M7DroF/browser.json` on Rig 2.

After teardown, all four leases were released and their system overlays,
readiness markers and network namespaces were gone. All four miners
returned accepted shares after restart, in 21.5–363.4 seconds. The fifth
Rig 2 miner was outside the pilot.

The 32 GiB desktop-only preflight for five guests needed approximately
7.5 GB more disk space on Rig 2 and 73.0 GB more on Rig 3 under the
existing reserve. Rig 4 passed the read-only storage, CPU, RAM and PCI
capacity check for five desktop guests. Rig 1 passed for three GPUs
under the default boot-display gate. The fourth requires the explicit
Rig 1 boot-GPU approval and its hardware checks. Game-overlay growth
is additional. The local GTA Enhanced and Legacy bases have virtual
sizes of 120 GiB and 160 GiB respectively on all four rigs.

The additive `multi-vm-gpu-booking-exclusion.sql` migration was tested
on isolated PostgreSQL after `scheduling-v2.sql`. PostgreSQL rejected
an overlap on one GPU and permitted independent GPUs, adjacent windows
and reuse after release. The legacy per-rig and account exclusions
also passed the regression suite when installed alongside it.
Production still uses the legacy scheduling path. No migration was
applied there.

Use a root-owned pilot bundle with a regular, root-owned
`rig4-repair-pearl-cdi.py` file at mode `0644`. The runner checks the
helper before detaching GPUs. Cleanup uses the original session token
after startup errors as well as normal shutdown. The updated recovery
journal stays pending until the miner returns an accepted share.

## Compact Ubuntu disks and shared games

`scripts/compact-ubuntu-golden.sh` builds a new compressed standalone
QCOW2 from an immutable golden image. It shrinks the ext4 filesystem
in a private scratch copy, preserves the GPT partition identifiers,
validates the new GPT and filesystem, and checks the output QCOW2
before publishing it. The caller supplies an empty root-owned
workspace at mode `0700` and makes the published directory traversable
for the QEMU identity after validation. Select it in the staging
runner with `--golden` and pass the matching `--disk-gib`.

The pilot still reserves the fully allocated worst case for every
system overlay, plus 20% of filesystem capacity and 16 GiB for host
and auxiliary space. The Rig 2 profile uses 24 GiB virtual per VM.
The Rig 3 profile uses 16 GiB per VM, with a 4.65 GiB physical
compressed golden image. Rig 3 had 7.37 GiB of additional headroom
after allowing five full overlays and the host reserve.

In the staging game profile the existing GTA disk attaches read-only
in QEMU. Ubuntu mounts the backing filesystem without replaying its
journal, and exposes a writable view with OverlayFS. Per-session
writes, including Steam metadata and Proton state, are bounded by
the private system disk. An OverlayFS isolation probe verified that
changing ownership and content in one upper layer leaves the base
and the other upper layer untouched. Full Steam update, real GTA
launch and save/restore still need testing against this profile.

The compact Rig 2 golden image occupies 6.52 GiB physically. A
five-VM trial verified 8 vCPU, 16 GiB RAM and a distinct RTX 4090 in
each VM. The five private-relay NVENC probes passed 51.18–55.16
seconds after QEMU start. Stopping the first guest took 8.2 seconds,
and each of the four remaining guests returned a new encoded frame
afterward. The trial evidence is `/var/tmp/p2-959bc040f55e` and
`/var/tmp/pcg-rig2-full-compact.log`. This trial used relay probes.
The earlier four-way Chrome test covers the authenticated player.

The filesystem retained about 24.3 GiB above the host reserve and
five fully allocated overlays. Cleanup removed all five overlays,
released the leases and cleared the VFIO journals. During final
teardown one guest needed the QMP quit fallback. All five Pearl
miners submitted accepted shares after restart, in 21.2–242.8 seconds.

The Rig 3 compact disk passed an 8-vCPU KVM boot without GPU
passthrough. Evidence is
`/var/tmp/pcg-rig3-compact-boot.nxab3QXJ/serial.log`. Five-way
hardware concurrency on Rig 3 remains to be tested.

Rig 4's opt-in controller scope is `PCG_MULTI_VM_RIGS=rig4`.
The isolated database test exercises two simultaneous application
requests and independent bookings on the same rig, GPU reuse
after release, the legacy 30-minute booking rule and transactional
rollback. The production gateway code can route a ready remote
WebSocket stream by session UUID. The production worker still
needs to publish that socket and implement on-demand lifecycle
ownership before the flag is enabled.

A Rig 3 guest also attached the installed GTA Enhanced build
`25971420` read-only. It modified the Steam manifest through one
OverlayFS view and verified that both the immutable base and a second
view retained the original checksum. Evidence is
`/var/tmp/pcg-rig3-shared-gta.i6MmpXhC/serial.log`.

## Fleet capacity at 8 vCPU

The Rig 4 trial used five 32 GiB private overlays and 16 GiB RAM per
guest. After the first guest stopped, all four survivors returned new
NVENC frames. All five Pearl miners submitted an accepted share after
restoration. The legacy worker passed the active-state check after the
hardware rollback. Evidence is `/var/tmp/p4-69df0f40a57a` on Rig 4 and
`/var/tmp/pcg-rig4-full-eight-vcpu.log` on the controller.

The Rig 1 trial used four 32 GiB private overlays and 16 GiB RAM per
guest. This included the explicitly approved boot GPU at
`0000:65:00.0`. Four distinct GPU UUIDs produced NVENC video, and the
three survivors each produced a new frame after stopping the first
guest. Evidence is `/var/tmp/p1-ec29bd81c3d4` on Rig 1 and
`/var/tmp/pcg-rig1-full-eight-vcpu.log` on the controller.

Rig 1 restored all four Pearl miners, with fresh accepted shares, and
the legacy worker returned to active. Rig 3 brought up five guests
using the 16 GiB compact profile and 16 GiB RAM each. All five distinct
RTX 5080 guests returned NVENC video in 51.05–80.86 seconds. Evidence is
`/var/tmp/p3-589b42215548` on Rig 3 and
`/var/tmp/pcg-rig3-full-eight-vcpu.log` on the controller.

Together with the Rig 2 trial these tests demonstrate 4 + 5 + 5 + 5
across independent per-rig runs. A simultaneous fleet-wide test and
application-level GTA qualification remain separate from this result.

## On-demand Rig 4 worker candidate

The remote worker accepts the root-owned configuration option
`"multi_vm": true` only on Rig 4. Its slot tasks claim independently
through the authenticated worker API. On the host a shared lock
excludes the legacy launcher, and a separate lock and journal track
each GPU's PCI transitions. The launcher uses the same Ubuntu disk
and network setup as the hardware trials. It publishes READY only
after checking the expected GPU, 8 vCPU, memory, NVENC and Steam
network access. The gateway uses a session-specific private
WebSocket relay.

On teardown, the worker preserves an Enhanced overlay if it cannot
verify the Vault checkpoint. A pending cleanup or PCI journal keeps
that slot out of admission. After successful hardware restoration,
a private settlement checkpoint makes retries safe if the controller
is temporarily unreachable.

The controller option is `PCG_MULTI_VM_RIGS=rig4` after the Rig 4
migration. The GTA pilot account remains valid. Additional accounts
need an explicit account ID in `PCG_GTA_ACCOUNT_IDS`. The current
production settings and workers stay on the legacy path until the
candidate passes the browser and game checks.

## Rig 4 on-demand browser trial

The isolated control plane at `/tmp/pcg-worker-e2e.z3yHpOvO` used the
real application routes, controller API, worker candidate and HTTPS
player. Test accounts submitted two concurrent start requests. Rig 4
allocated `41:00.0` and `81:00.0`. Both guests attached the installed
GTA Legacy base read-only and used private disk writes and isolated
Steam egress. Both reached READY at approximately 132 seconds from
the request, including a guest NetworkManager wait-online delay.
Each guest used about 2.7 GiB of physical overlay space at teardown.

Both Chrome contexts received video. Cross-account stream tickets were
rejected. Stopping A via the player closed its socket while B continued
at 58–60 FPS, then passed fullscreen and reconnect. A's GPU returned to
walk-in options after hardware cleanup, while the other slot was still
settling. The test qualifies application-to-player startup and scoped
shutdown. It did not sign in to Steam or Rockstar, start GTA gameplay
or verify in-game audio, mouse and keyboard. Evidence includes
`browser.json` and `worker.log` in the local QA directory.

Both on-demand sessions settled as COMPLETED, with fresh accepted
Pearl shares before finalization. The subsequent host check found all
test leases released and no private overlays, test namespaces, firewall
tables or pending PCI transitions. The legacy worker returned to active.
Rig 3 likewise restored all five miners, each with an accepted share,
and its legacy worker returned to active.

## Coordinated application trials

The worker now uses per-rig compact disk profiles and reviewed GPU
identity, egress subnet and uplink. Read-only game and Steam cache
inodes are pinned inside each private workspace. This also covers Rig 1,
where QEMU cannot traverse the host's private libvirt directory. The
pin creates no second copy of either image. The worker explicitly
identifies multi-VM mode when advertising and claiming a GPU.

In `/tmp/pcg-fleet-e2e.mZpmGjxh`, Rig 2 and Rig 3 simultaneously reached
READY from real staging application requests. A 30-minute extension
on a running hardware session was accepted and returned the same
receipt on retry. The two remaining players then streamed in Chrome.
Stopping the first left the second at 60 FPS, with fullscreen and
reconnect confirmed. The initial browser retry revealed that the
expiry dialog could cover the reconnect button. Reconnect warnings
now leave that button available. Browser evidence is `browser23.json`.

The Rig 1 repeat in `/tmp/pcg-rig1-e2e.Ti05ae3S` passed two hardware
launches through the same controller, after fixing the immutable
asset path access without changing host permissions. Both players
displayed video, and the survivor continued at 60 FPS after the first
stopped. This tests coordinated playback across Rig 2 and Rig 3 and
per-rig application startup on all four rigs. Fleet-wide concurrency
at 19 was not attempted in this round.

The Rig 2 input and audio trials used the authenticated browser application
and physical GPUs. A generated tone in the guest produced nonzero decoded
playback in Chrome (peak sample 0.432). The input repeat observed the test
keystroke, mouse button and mouse motion in the guest X11 window. These were
desktop probes using the GTA Legacy image and library. Gameplay with a
licensed Steam/Rockstar QA session remains unverified. Evidence is in
`/tmp/pcg-input-local-e2e.q0KR1TiZ/browser.json` and
`/tmp/pcg-input-x11-e2e.MBk6nBMB/browser.json`.

A delayed accepted Pearl share during the Rig 4 QA trial arrived after
its worker watchdog fired. The VM overlays and egress state were already
cleaned. The target miner's GPU UUID and accepted share were verified
before reconciling the QA journal. The candidate now records the pending
settlement before hardware recovery and retries that recovery under the
same GPU lock. Production retained the legacy worker during these changes.
