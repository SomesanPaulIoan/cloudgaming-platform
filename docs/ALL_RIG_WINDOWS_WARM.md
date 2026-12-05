# CloudGaming Windows warm all-rig deployment

## Capacity

The catalog exposes one prewarmed Windows guest per physical GPU:

| Rig | GPUs | Host runtime |
|---|---:|---|
| rig1 | 4 | `pcg-v2-windows-catalog@warm-rig1-<slot>.service` |
| rig2 | 5 | `pcg-v2-windows-catalog@warm<slot>.service` |
| rig3 | 5 | `pcg-v2-windows-catalog@warm-rig3-<slot>.service` |
| rig4 | 5 | `pcg-v2-windows-catalog@warm-rig4-<slot>.service` |

Each guest keeps Windows running under a limited idle account. Pearl runs in
the guest while no player is attached. A lease stops and verifies the miner
before attaching a portable profile and one verified read-only game image.
Cleanup detaches both disks and returns to the idle account before mining is
resumed.

## Immutable assets

Every remote host stores one copy of:

- `windows-client-26100.qcow2`
- `gta-enhanced-25971420-native.qcow2`
- `cs2-27045800.qcow2`

Game assets are opaque QCOW2 images shared read-only by every seat. Only the
small per-session QCOW2 overlays and system overlays are writable. The images
are checked against fixed SHA-256 values before a worker starts.

The deployed release is `/opt/cloudgaming-windows-all-20261204T1443Z`.
It is read-only and includes `SHA256SUMS`; `/opt/cloudgaming-windows-all-current`
is switched only after the manifest verifies on the target host.

The release also contains pinned, Microsoft-signed VC++ 2019 and DirectX
Jun2010 installers under `windows-redist/`. Each permanent guest installs them
once during boot when the Steam completion keys are absent. The installers are
hash-checked on the host and Authenticode-checked in Windows; temporary copies
are removed after the keys are confirmed.

## Portable profiles

The encrypted profile store is mounted from
`/var/lib/pcg-windows-catalog/profile.luks` only by
`pcg-windows-profile-volume.service`. Remote workers use a dedicated
Tailscale/SSH key to pull the selected account volume from the authoritative
Rig 2 store before attachment and push it back after detach. A revision marker
avoids copying an unchanged profile. A failed upload remains marked dirty and
is retried before the local copy can be overwritten.

## Selection and admission

Workers advertise `idle`, `busy` or `fault` in `windows_catalog_slots` while
polling for leases. The public catalog only offers an idle slot with a
heartbeat newer than 30 seconds. This tolerates periodic cached Windows
licensing/QGA probes without removing healthy capacity. A starting, cleaning
or failed VM is not selectable.

Media remains direct UDP. Rig 1, Rig 2 and Rig 3 use distinct port bands behind
the shared public IPv4; Rig 4 uses its own public IPv4 and port band.

## Validation on 4 December 2026

- GTA Enhanced reached a visible game frame in an external Hostinger Chrome
  session on Rig 1 (`17:00.0`) and Rig 4 (`42:00.0`). The final release test on
  Rig 1 reached the first browser game frame after 329.2s.
- CS2 reached its first browser game frame on Rig 3 (`01:00.0`) and on the
  final release on Rig 4 (`41:00.0`), where it took 188.6s. The immediate stop
  after the test finalized as `COMPLETED`; the earlier misclassification as
  `FAILED` was repaired.
- The final catalog query reported 19/19 slots idle, fresh, with no active
  session and advertising both AppIDs `3240220` and `730`.
- The focused Windows/catalog suite passed 46 tests with 6
  isolated-PostgreSQL skips. The browser player suite passed 15/15 tests.
- `pcg-gpu-power-limit.service` is installed, enabled and hash-identical on all
  four rigs. All four hosts report SMART health `PASSED`.

Warm-seat preparation on Rig 4 with the profile already local took 60.90s
(`network=0.01s`, `library=0.06s`, `profile=5.95s`, `console=12.08s`,
`steam-selection=3.53s`, `guest=39.27s`). The first visible GTA frame still
arrived later because Steam initializes its window and GTA loads its online
menu; measured browser time was 203.476s on that slot. This is materially
better than the original 5-8 minute path, but the 90-second target is not yet
met for a cold Steam/GTA launch. The next meaningful optimization must keep a
per-account Steam process initialized before checkout or use a shorter game
launch path; reducing SSD allocation alone cannot close that gap.

## Operations

Start or stop one seat:

```bash
sudo systemctl start pcg-v2-windows-catalog@warm-rig3-41.service
sudo systemctl stop pcg-v2-windows-catalog@warm-rig3-41.service
```

Inspect a seat:

```bash
systemctl status pcg-v2-windows-catalog@warm-rig3-41.service
sudo journalctl -u pcg-v2-windows-catalog@warm-rig3-41.service -f
```

The worker owns GPU/PCI transitions. Do not stop a host Pearl container by
hand while the corresponding service is active.

## Rollback

Remote configuration and old-worker state are preserved under
`/var/backups/cloudgaming-rig{1,3,4}-linux-retirement.*`. Old game/image
inventories are preserved as text manifests in the matching
`*-linux-games-retired.*` directories. To roll back a seat, stop its Windows
service and wait for QEMU exit and host Pearl recovery. The old
`pcg-rig-worker.service` remains disabled and must not run concurrently with
the warm service.
