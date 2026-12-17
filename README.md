# CloudGaming.ro

**Browser-based cloud gaming platform with dedicated NVIDIA GPUs, Windows 11 Pro virtual machines, direct WebRTC/NVENC streaming, commerce, scheduling, and administrator-only Developer Full Access.**

> **Archive status — hibernated 2026-12-17.**  
> This repository preserves the source code, Git history, branches, measurements,
> architecture notes, and engineering evidence produced while building the
> CloudGaming.ro platform. Runtime data, VM disks, credentials, private keys,
> database dumps, and provider secrets are intentionally excluded.

## Start here: repository map

The project evolved in parallel worktrees with independent histories. All of
them are preserved in this repository.

| Branch | Contents |
| --- | --- |
| `main` | Archive entry point and original published CloudGaming.ro source snapshot. This README is the canonical overview. |
| `developer-full-access` | Complete V2 / Windows runtime implementation: QEMU/KVM Windows 11 Pro warm VMs, VFIO GPU passthrough, WGC/DXGI capture, NVENC/Media Foundation H.264, direct WebRTC UDP, virtual displays, Developer Full Access, native 1080p pipeline, telemetry, QA scripts, and evidence. |
| `master` | Live public origin / storefront branch: public CloudGaming.ro site, cinematic 2027 design, accounts, email and Google auth, Steam linking, catalog, wallet, commerce, scheduling, dashboard, customer Windows streaming, and Developer Full Access integration. |
| `streaming-performance-20261207` | Streaming latency, pacing, capture, encoder, input, and browser measurement evidence from the 1440p60 investigation. |
| Other branches and tags | Milestone snapshots retained for history: storefront design iterations (`visual-premium-black-green-2027`, `cinematic-art-direction-final`, `customer-navigation-library`, `how-it-works-designer-2027`, `final-polish-conversion-2027`, `hero-copy-performance-2027`) and production-hardening releases. |

Because `developer-full-access` and `master` have separate root histories, use
the branch that matches the part of the system you need:

- **Windows GPU VM / streaming runtime / Developer Full Access:** `developer-full-access`.
- **Public website / control plane / commerce / scheduling:** `master`.
- **Streaming experiment evidence:** `streaming-performance-20261207` and the
  `docs/evidence/` directories.

## What was built

### Public platform and 2027 storefront

- Flask/Jinja public site and control plane with a responsive cinematic 2027
  landing page, catalog, pricing, FAQ, legal pages, and admin dashboard.
- Public game catalog backed by PostgreSQL, with favorites, search, filters,
  per-rig installation state, cover artwork, and public availability counters.
- Beta access-request settings with audit history and an account state machine:
  `EMAIL_UNVERIFIED`, `PENDING_APPROVAL`, `APPROVED`, `REJECTED`, `SUSPENDED`.
- Email confirmation, password reset, HTML/plain-text notification templates,
  Google sign-in, Steam OpenID linking, Cloudflare Turnstile support, admin
  approval/suspension/restore workflows, and contact/access-request mailers.
- SEO metadata, structured data, Open Graph images, sitemap, robots rules, and
  `noindex` private pages. The production 2027 homepage reached Lighthouse
  98–100 scores during qualification.
- Responsive verification in Chromium, Firefox, and WebKit across mobile,
  tablet, laptop, and desktop widths.

### Accounts, commerce, and wallet

- Playtime wallet backed by an idempotent ledger, credit packages, account
  history, and administrator adjustments.
- Commercial package and Founder Pack flows: the 100-hour package, limited
  Founder Pack with concurrency control, payment confirmation, idempotent
  crediting, expiry, and refund handling.
- Durable commerce worker for provider callbacks, reconciliation, invoice
  generation, and transactional email. Payment and SMS integrations remain
  gated by provider configuration and commercial approvals.
- Compensation logic for sessions ended prematurely through platform fault,
  including credit return and founder-approved bonus rules.

### Scheduling and multi-rig fleet

- Persistent scheduler, optional reservations, waitlist, booking events,
  dynamic capacity, per-rig GPU inventories, and one-session-per-rig/GPU
  allocation policies.
- Four rigs and 19 GPU slots were integrated:

| Rig | Host CPU | GPUs | Windows slots |
| --- | --- | ---: | ---: |
| Rig 1 | Intel i9-10980XE | 4 × RTX 4080 / 4080 SUPER | 4 |
| Rig 2 | AMD EPYC 7402P | 5 × RTX 4090 | 5 |
| Rig 3 | AMD EPYC 7402 | 5 × RTX 5080 | 5 |
| Rig 4 | AMD EPYC 7402 | 5 × RTX 5080 | 5 |

- Each Windows slot uses QEMU/KVM with Q35, OVMF Secure Boot, virtual TPM 2.0,
  VirtIO storage/network, VFIO GPU + audio passthrough, and independent
  per-session overlays and egress.
- Permanent warm Windows 11 Pro VMs keep the guest alive between leases.
  Idle guests support Pearl mining; the scheduler quiesces the GPU and verifies
  release before handing it to a customer, then restores mining after cleanup.
- Hardware fences, lease journals, QMP/QGA verification, rollback copies, and
  per-GPU recovery flows protect against stuck VFIO devices and interrupted
  cleanup.

### Browser streaming V2 (WebRTC + NVENC)

- Direct WebRTC UDP transport with an authenticated HTTPS signaling gateway,
  short-lived ICE/TURN credentials where needed, and strict candidate/address
  validation.
- GStreamer capture pipeline:
  - Windows Graphics Capture (WGC) or DXGI desktop/window capture;
  - D3D11 GPU conversion/scaling to NV12;
  - hardware H.264 encoding through Media Foundation (`mfh264enc` on NVENC) or
    `nvd3d11h264enc` depending on profile;
  - zero-latency RTP payloading, GCC pacing, ULP/RED FEC, DTLS/SRTP, and direct
    UDP delivery;
  - WASAPI system loopback audio → Opus (10 ms frames in the low-latency
    profile) with bounded playout delay.
- Browser player with `<video>` + WebRTC DataChannels, fullscreen, pointer
  lock/raw mouse (`unadjustedMovement`), keyboard/gamepad/wheel input,
  reconnect handling, and configurable diagnostics.
- Telemetry covers browser FPS (`requestVideoFrameCallback` and `rAF`),
  decoded RTP FPS, ICE RTT, receive bitrate, decode time, jitter buffer,
  packet loss, dropped frames, input rates, guest capture/encode FPS,
  NVENC bitrate/latency, GPU/VRAM/CPU, and an estimated end-to-end latency
  budget.

### Windows gaming fleet

- Windows 11 Pro build `26300.9457`, 8 vCPU / 16 GiB RAM / 96 GiB virtual disk
  per slot, immutable golden images, read-only game libraries, and encrypted
  persistent profiles.
- Read-only NVMe library images mounted through QEMU with per-session overlays;
  verified storage-offline transitions prevent profile/library corruption.
- Steam prerequisite bootstrap, native Steam client provisioning, per-account
  persistent profiles, Windows Credential Manager/DPAPI compatibility, and
  controlled first-login flows.
- Save Vault with versioned, checksummed, allowlisted game saves for GTA V
  Enhanced, plus profile sync between rigs.
- Game catalog includes GTA V Enhanced, GTA V Legacy, Counter-Strike 2,
  Hogwarts Legacy, Cyberpunk 2077, Red Dead Redemption 2, Dota 2, Overwatch 2,
  PUBG: BATTLEGROUNDS, War Thunder, and Warframe. Qualification and legal
  status differ per title; see `docs/`.
- Dedicated Linux/Ubuntu streaming alternatives were evaluated alongside
  Windows: Selkies, Sunshine, Moonlight, direct WebRTC receivers, and
  native/test pattern pipelines are preserved in `guest/` and `scripts/`.

### Developer Full Access

- A dedicated developer mode on Rig 2, slot `warm01`, RTX 4090, isolated from
  commercial reservations and wallets.
- Persistent Windows 11 Pro administrator desktop (`pcg-dev`), persistent `P:`
  profile, mounted game libraries, and a dedicated `developer_vms` state
  machine in PostgreSQL.
- Browser page at `/admin/developer/desktop` with Start, Stop, Restart,
  Reconnect, audio toggle, pointer lock, fullscreen, and a real-time performance
  overlay. The VM remains alive when the browser closes.
- Dedicated media pipeline: Virtual Display Driver (VDD) 26.12.3, WGC capture,
  GPU NV12 conversion, `mfh264enc` H.264, CBR 12 Mbps, GOP 60, Opus audio, and
  direct WebRTC UDP.
- Guest and browser telemetry is stored in `developer_vms.metrics` and rendered
  in the overlay. Measured values are separated from estimates; RTT is reported
  as transport RTT only, not full input-to-display latency.
- In December 2026 the developer VM was changed from a 2560×1440 desktop with a
  1080p downscale to **native 1920×1080 end-to-end** (VDD → WGC → NV12 →
  NVENC), to reduce pipeline load and improve fluidity.
- The overlay's `refresh_fps` reporting bug was fixed: `Refresh browser (rAF)`,
  `Interval cadru rVFC`, display cadence, and browser playback quality are now
  available for diagnosing presentation smoothness.

### Observability, QA, and operations

- Health monitor, incident tracking, alert debouncing/deduplication/reminders,
  external Hostinger monitoring, and capacity/catalog views.
- Backup and recovery tooling: PostgreSQL dumps, Git bundles, checksums,
  encrypted GPG backups, rollback directories, and service-level recovery
  procedures.
- Extensive automated tests (Python `unittest` plus Node `.test.mjs` suites)
  covering API/auth, commerce, scheduling, Windows storage, VFIO, TURN, save
  vault, streaming, player input, profile transitions, and VDD canaries.
- Browser-level QA scripts using Playwright/Chromium for login, catalog,
  streaming, latency correlation, input-to-present measurements, and
  Developer Full Access.

## End-to-end streaming architecture

```text
Browser (HTTPS)
  │  auth + signaling + short-lived ICE/TURN credentials
  ▼
Control plane / gateway (Flask + Gunicorn + stream_gateway)
  │  lease, scheduling, session state, WebRTC offer/answer
  ▼
Rig worker (systemd)
  │  QEMU/KVM Windows 11 Pro + VFIO GPU/audio + TAP/VirtIO network
  ▼
Windows guest
  │  WGC/DXGI capture → D3D11 NV12 → NVENC/Media Foundation H.264
  │  WASAPI loopback → Opus
  │  GStreamer WebRTC (GCC pacer, FEC, RTP/RTCP, DTLS/SRTP)
  ▼
Direct UDP (or validated TURN relay)
  ▼
Browser player: decode → jitter buffer → presentation → input DataChannels
```

Two transport/deployment styles are preserved:

- **Windows direct WebRTC:** closest to the production target, with dedicated
  per-slot UDP ports and a hidden/virtual display for headless GPU operation.
- **Linux/Ubuntu Selkies and Sunshine/Moonlight:** staging and comparison
  paths retained in the repository for benchmarking and fallback research.

## Engineering process and timeline

### November 2026 — control plane and first GPU passthrough

- Built the initial control plane, PostgreSQL schema, account/auth model,
  wallet ledger, scheduler, and basic admin dashboard.
- Integrated the first QEMU/KVM GPU passthrough workflow and an idle-mining
  policy that releases a GPU for a customer session and restores Pearl mining
  after cleanup.
- Evaluated browser streaming options in successive phases: Selkies,
  Sunshine + Moonlight, WebSocket relays, and direct WebRTC/UDP.
- Added measurement instruments for RTP pacing, capture, encoder, browser
  decoding, input, audio, and presentation timing.

### Late November 2026 — Windows 11 Pro and the direct WebRTC pipeline

- Staged Windows 11 Pro under QEMU/KVM with OVMF Secure Boot, virtual TPM,
  VirtIO, VFIO GPU + audio, and QGA/QMP control.
- Implemented WGC and DXGI capture probes, D3D11 conversion to NV12, NVENC
  H.264 encoding, Opus audio, and direct WebRTC UDP pacing.
- Built the private Windows media sender, input DataChannels, pointer lock,
  fullscreen behavior, and browser telemetry.
- Ran latency and cadence phases on Rig 1/Rig 2 and MacBook Chrome, including
  LAN and WAN direct-UDP tests, 1440p and 1080p profiles, and Sunshine/Moonlight
  reference comparisons.
- Isolated and fixed recurring issues: capture queue depth, `num-buffers` EOS
  behavior, NVENC backpressure, GCC pacing, input coalescing, and audio/playout
  timing.

### 3–5 December 2026 — Windows fleet, 19 GPUs, CS2/GTA catalog

- Moved the fleet to Windows 11 Pro and permanent warm VMs.
- Rolled out 19/19 Windows slots across Rig 1–4: 4 + 5 + 5 + 5 GPUs.
- Added CS2 and GTA V Enhanced catalog flows, CS2 USB library identification,
  QCOW2 backing-chain validation, and shared read-only game libraries.
- Fixed Steam profile/credential persistence (DPAPI/Windows Credential Manager
  stability), Steam EULA surfacing, and the per-slot Pearl miner worker
  identities.
- Added the Save Vault, per-account encrypted profiles, library detach/online
  transitions, and cleanup timing reductions.

### 6–12 December 2026 — commercial storefront, game auth, and fleet hardening

- Delivered the 2027 commercial experience: landing page, Founder Pack,
  account lifecycle, pricing, commerce, invoices, SMS/payment provider
  abstractions, admin workflows, SEO, and accessibility/performance checks.
- Added GTA V Enhanced/Legacy and Steam authentication automation, EULA
  handling, Rockstar Launcher window recovery, and signed-binary verification.
- Pinned Rockstar SDK depots and Steam install scripts to qualified manifests
  to avoid `RunningInstallScript`/update loops.
- Diagnosed and fixed Windows Defender CPU churn, Tamper Protection behavior,
  host memory reserve sizing, and QGA/guest-exec stalls.
- Qualified 1440p60 WGC/DWM capture, reviewed a WGC 4 ms plugin, and improved
  direct-ICE/relay onboarding and latency attribution.
- Validated 20/20 profile transition cycles, restored the fleet after GPU/VFIO
  recovery, and paused commercial rollout pending licensing and publisher
  approvals.

### 15–17 December 2026 — Developer Full Access and native 1080p

- Added the dedicated Developer Full Access slot on Rig 2 `warm01` (RTX 4090).
- Added the VDD 26.12.3 virtual display path, admin desktop page, signaling,
  persistent developer profile, game libraries, metrics overlay, and QA scripts.
- Measured the developer latency profile on 2026-12-15:
  WGC capture → encoder P50 0.24 ms / P95 0.51 ms, encoder 5.05 / 9.34 ms,
  browser decode 1.79 / 2.18 ms, ICE RTT 16 / 29 ms, jitter buffer
  7.46 / 11.23 ms; estimated end-to-end P50 53.4 ms / P95 71.2 ms in one
  window and P50 49.5 ms / P95 87.7 ms in the next.
- Tested Hogwarts Legacy in the developer VM. First-run shader compilation
  lasted ~9 min 33 s on 8 vCPU with the guest CPU saturated and the RTX 4090
  idle in a low power state (P8/P5, 4–6%). After compilation the GPU moved to
  P0 (~30–44% utilization), capture/NVENC held ~60 FPS, loss stayed 0%, and
  decode was ~2–3 ms.
- Investigated choppiness during the game's intro cinematic:
  - the intro is a 4K Bink `.bk2` video at **30 FPS** (header 30/1), not 60 FPS;
  - Hogwarts presented the intro at ~30.6 FPS with intervals p50 32.5 ms /
    p95 36.9 ms / p99 39.3 ms;
  - the sender trace at 1440p showed WGC capture jitter (p95 19.2 ms,
    p99 21.6 ms) and encoded/WebRTC handoff jitter (p95 23.3 ms, p99 40 ms,
    max 65 ms);
  - the browser decoded ~60 FPS but reported only ~36–41 FPS displayed
    (`requestVideoFrameCallback` p99 ~41), pointing to a client display/browser
    presentation cap or compositor throttling.
- Changed the developer VM to native 1920×1080 end-to-end:
  VDD mode, Windows desktop, WGC capture, and NVENC input all 1920×1080 at
  60 Hz, with CBR 12 Mbps retained.
- Fixed the `refresh_fps` telemetry bug and added display cadence and
  `videoPlaybackQuality` to the recorded metrics so the client presentation
  question can be settled on the next session.
- The Windows runtime release at hibernation is
  `/opt/cloudgaming-windows-all-20261217T0940Z`; the worker reported
  `Permanent Windows 1920x1080 virtual display verified` and
  `Developer Full Access worker ready for leases`.

### 17 December 2026 — hibernation

- All source changes from the two active worktrees were committed into their
  respective branches, together with evidence and QA artifacts.
- Branch and tag histories were retained; no runtime databases, VM images,
  private keys, or provider credentials were committed.
- The project is archived for hibernation in
  `https://github.com/SomesanPaulIoan/cloudgaming-platform`.

## Measured results and benchmarks

Measurements below are from the committed reports under `docs/`; they are
engineering measurements, not marketing guarantees.

| Area | Result |
| --- | --- |
| Browser streaming baseline | 1080p60 H.264 + Opus over direct WebRTC UDP; 0% packet loss in qualified windows; RTT roughly 16–32 ms on tested LAN/VPS routes; browser decode ~1.8–5 ms. |
| Producer/capture | WGC/DXGI capture probes, D3D11 NV12 conversion, NVENC/MFT hardware encoding; WGC 4 ms plugin and DWM 60 Hz experiments documented in `docs/STREAM_PHASE*.md`. |
| Latency budget (dev profile, 2026-12-15) | Capture 0.24/0.51 ms, encode 5.05/9.34 ms, decode 1.79/2.18 ms, RTT 16/29 ms, jitter buffer 7.46/11.23 ms (P50/P95); estimated end-to-end P50 ~50–53 ms, P95 ~71–88 ms. |
| Windows fleet | 19/19 Windows 11 Pro VMs across Rig 1–4; permanent warm slots; Pearl mining confirmed during idle; profile transition suite 20/20. |
| Save Vault and storage | Read-only golden images/libraries, per-session overlays, QCOW2 backing-chain checks, versioned/checksummed GTA saves, storage-offline transitions. |
| Developer Full Access | Dedicated RTX 4090 Windows VM, VDD virtual display, WGC→NVENC→WebRTC direct; 1080p60 native, CBR 12 Mbps, Opus 128 kbps. |
| Test suites | 28 control-plane/alerting tests, 43 targeted Windows tests in qualification runs, 15/15 browser player tests, plus targeted VDD/dev-access tests added in December 2026. Some mixed-suite hardware/environment tests remain environment-dependent. |

## Known limitations and open work at hibernation

1. **Commercial/legal rights:** Windows 11 Pro licensing for hosted multi-user
   VMs, NVIDIA GeForce hosting/NVENC terms, Valve/Steam and publisher terms
   (Rockstar, WB, CD PROJEKT, Blizzard, KRAFTON, Gaijin, Digital Extremes), and
   artwork/game distribution rights must be confirmed before commercial
   launch. The technical fleet ran in QA/validation mode.
2. **Game coverage:** GTA V Enhanced, GTA V Legacy, CS2, Hogwarts Legacy,
   Cyberpunk 2077, RDR2, and additional catalog titles are present in the
   code/catalog; not every title has a completed login → gameplay → save →
   cleanup qualification matrix. Some Steam/Rockstar/EULA/installer flows and
   authentication blockers remain documented in `NEXT_SESSION_HANDOFF.md`.
3. **Fluidity investigation:** the 35–41 FPS displayed vs ~60 FPS decoded
   discrepancy observed in the developer browser has not yet been re-measured
   after the native 1080p switch and `refresh_fps` fix. The next engineering
   step is to distinguish client display refresh/power mode from browser
   compositor throttling and from WGC/encoder frame-pacing jitter.
4. **Developer VM sizing:** the developer VM used 8 vCPU / 16 GiB RAM at
   hibernation. A 16 vCPU / 24 GiB profile was recommended for heavy titles
   such as Hogwarts Legacy, whose first-run shader compilation was CPU-bound.
5. **WAN/TURN and fleet-wide qualification:** forced TURN relay, all 19 GPUs
   under WAN conditions, long-session A→B→A profile/save transitions, and
   startup/cleanup timings after the Windows 11 Pro/Defender golden changes
   require hardware validation.
6. **Commercial activation:** payment/SMS provider activation, invoicing
   approvals, legal pages, and commercial account gating remain separate from
   the technical platform.

## Repository layout

| Path | Purpose |
| --- | --- |
| `app.py`, `stream_gateway.py`, `templates/`, `static/` | Control plane, public site, auth, catalog, dashboard, player and developer UI |
| `commerce.py`, `commerce_worker.py`, `payment_providers.py`, `account_services.py` | Wallet, ledger, payments, invoices, access workflows |
| `scheduling.py`, `multi_vm.py`, `multi_vm_leases.py`, `inventory.py` | Booking, waitlist, capacity, rig/GPU admission and leases |
| `windows_*.py`, `guest/windows/` | Windows 11 Pro fleet, VFIO/QEMU, warm VMs, WGC/NVENC/WebRTC sender, VDD, profile/save storage, developer mode, QA probes |
| `staging_*.py`, `guest/` | Ubuntu/Selkies/Sunshine/Moonlight staging, GPU passthrough and network probes |
| `game_vault.py`, `schema.sql`, `migrations/` | Save vault, catalog and commerce schema |
| `scripts/` | Deployment, build, QA, streaming benchmark, evidence collection and recovery scripts |
| `deploy/` | systemd units, drop-ins and service examples |
| `docs/` | Architecture, streaming phases, latency/performance reports, runbooks and engineering evidence |
| `tests/` | Python and Node automated tests |

## Running and testing

### Python control plane

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export DATABASE_URL='dbname=cloudgaming_dev host=/var/run/postgresql'
export APP_ORIGIN='http://127.0.0.1:8873'
.venv/bin/python app.py admin@example.com
.venv/bin/gunicorn --bind 127.0.0.1:8873 app:app
```

Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_USER`, and SMTP credentials
through environment variables or systemd credentials. Payment, SMS, Turnstile,
Google, Steam, and TURN secrets are likewise supplied outside Git.

### Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
node --test tests/*.test.mjs
```

Set `TEST_DATABASE_URL` to an isolated PostgreSQL database for database
integration tests. Windows/VM/GPU tests require the matching QEMU/KVM, VFIO,
Windows golden images, and guest runtime; they are intentionally not runnable
on a generic laptop or CI container.

### Windows runtime

The Windows runtime expects an immutable release under
`/opt/cloudgaming-windows-all-<timestamp>Z`, root-owned systemd units such as
`pcg-v2-windows-catalog@warm01.service`, a dedicated VDD driver package,
Windows golden images, game library volumes, and VFIO-bound GPUs. The worker
re-verifies SHA-256 manifests and driver signatures at startup.

## Deeper documentation

The repository contains detailed engineering reports, including:

- `docs/ARCHITECTURE.md`, `docs/CLOUDGAMING_2027_RELEASE.md`,
  `docs/COMMERCIAL_READINESS.md`, `docs/COMMERCIAL_BLOCKERS.md`
- `docs/STREAM_PHASE*.md`, `docs/STREAMING_PERFORMANCE_20261207.md`,
  `docs/STREAM_QUALITY_BASELINE.md`, `docs/STREAM_PHASE13_PREMIUM.md`
- `docs/WINDOWS11_STAGING.md`, `docs/WINDOWS11_STORAGE.md`,
  `docs/WINDOWS_PILOT_ENGINEERING_AUDIT.md`,
  `docs/WINDOWS_PILOT_GOLDEN_PERFORMANCE.md`
- `docs/PERSISTENT_MACHINES.md`, `docs/SCHEDULING_V2.md`,
  `docs/MULTI_RIG_UBUNTU_STAGING.md`, `docs/RIG4_DUAL_VFIO_STAGING.md`
- `docs/developer-full-access.md`, `docs/GAME_LIBRARY_VAULT.md`,
  `docs/TROUBLESHOOTING.md`, `docs/TEST_RESULTS.md`
- `CLOUDGAMING_V2_PROGRESS.md`, `NEXT_SESSION_HANDOFF.md`,
  `DEEPSEEK_HANDOFF.md`, `WINDOWS_PILOT_CHECKLIST.md`,
  `C2_PRODUCTION_ACCEPTANCE.md`

## Archive and security notes

- `runtime/`, `.venv/`, `.env*`, `*.qcow2`, `*.iso`, `*.img`, private keys,
  `secrets/`, `windows-redist/`, and local database/VM data are excluded from
  Git.
- A pre-archive scan checked the working trees and all reachable Git history
  for private-key headers, GitHub/OpenAI/AWS/Google/Slack tokens, TURN secrets,
  and the live TURN secret; no credential material was found in the archived
  objects.
- Credentials, provider files, private keys, and production configuration remain
  on the infrastructure and must never be copied into the repository.
- Archive date: **2026-12-17**. Project status: **hibernated**, technically
  documented and reproducible for future work.
