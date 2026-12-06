# Night-shift handoff — five new free games

## Objective

Finish Dota 2, Overwatch 2, PUBG, War Thunder and Warframe end to end:

1. Wait for downloads and Steam installation to complete.
2. Verify every manifest, payload and executable.
3. Commit the download overlay into the 912 GiB base library.
4. Recalculate the base SHA-256 and update Rig 2 configuration.
5. Distribute the final library to Rig 1, Rig 3 and Rig 4.
6. Add all five titles to the public catalog, metadata and UI covers.
7. Make real game launch, process detection, cleanup and mining recovery
   work on all four rigs.
8. Mark builds `READY` only after the real launch test passes.

## Running download VM

```text
workspace=/var/tmp/pcg-steam-download-20261205-expanded
qemu_pid=2572079
tpm_pid=2572077
qmp=/var/tmp/pcg-steam-download-20261205-expanded/qmp.sock
agent=/var/tmp/pcg-steam-download-20261205-expanded/agent.sock
library_overlay=/var/tmp/pcg-steam-download-20261205-expanded/library.qcow2
library_base=/var/lib/pcg-windows-catalog/assets/steam-library-20261205-4games.qcow2
```

The base image is already expanded from 512 GiB to **912 GiB**. The NTFS
volume is `G:` with the existing four games visible. At handoff the last
observed free space inside Windows was about 193.5 GB because Steam had
allocated/staged data for the five new games.

NoVNC is running through Tailscale:

```text
https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net:8443/vnc.html?autoconnect=true&resize=scale
```

The user's Steam account is logged in inside this VM. Do not recreate the VM
or kill it before checking download state.

## Download identities

| Title | AppID | Expected install dir | Primary executable |
|---|---:|---|---|
| Dota 2 | 570 | `dota 2 beta` | `game\bin\win64\dota2.exe` |
| Overwatch 2 | 2357570 | `Overwatch` | `Overwatch.exe` |
| PUBG: BATTLEGROUNDS | 578080 | `PUBG` | `TslGame\Binaries\Win64\TslGame.exe` |
| War Thunder | 236390 | `War Thunder` | `win64\aces.exe` |
| Warframe | 230410 | `Warframe` | `Warframe.x64.exe` |

At handoff all five manifests had `StateFlags=1026` and non-zero staging
progress. Wait for `StateFlags=4` in:

```text
G:\SteamLibrary\steamapps\appmanifest_<APPID>.acf
```

Record the final `buildid`, `SizeOnDisk`, executable SHA-256 and file count.
Replace the temporary `build="0"` metadata.

## Current repository changes

The last committed catalog release is:

```text
cloudgaming-v2 aa2c222 / production-hardening-20261205-r15-four-game-catalog
private-cloud-gaming 1d07b4c / production-hardening-20261205-r8-control-plane-four-game-catalog
```

Uncommitted work already started for the five titles:

- entries in both `windows_games.py` files using the expected paths above;
- official Steam covers `library-{570,2357570,578080,236390,230410}.jpg`;
- frontend titles, features, covers and workspace artwork;
- `start-download-vm.py --gib/--library-base` support.

The expected paths must still be confirmed against the completed installs.

## Fleet state

- All 19 slots were healthy before the download work: `idle`, fresh heartbeat,
  six advertised AppIDs and accepted Pearl shares.
- Runtime deployed on all hosts: `/opt/cloudgaming-windows-all-20261205T2100Z`.
- Do not delete:

```text
/var/lib/pcg-windows-catalog/rollback/20261205-pre-win11pro/
/var/lib/pcg-windows-catalog/profiles/
/var/lib/pcg-windows-catalog/assets/steam-library-20261205-4games.qcow2
```

After the overlay is committed, that base becomes the new canonical combined
library and must get a new sidecar SHA and new configuration value.

## Existing critical blocker

Real customer leases reach `BOOTING_VM`, authenticate the portable
`pcg-client` profile and load the NTFS profile hive, but Windows returns to
`LogonUI` with:

```text
session-4-token-error-1008
```

This blocked real launch qualification for the previous four titles. Do not
pretend the games are tested. Work through the console-token/logon problem
using the logged-in Steam VM, the user's Tailscale laptop and the existing
diagnostic logs/scripts. Preserve mining fallback after every experiment.

## Relevant documents

- `NEXT_SESSION_HANDOFF.md`
- `docs/FOUR_GAME_CATALOG_20261205.md`
- `scripts/start-download-vm.py`
- `scripts/rollout-four-game-catalog.py`
- `/etc/pcg-windows-catalog-warm*.json`

## Safe disk-cleanup result

Rig 2 was cleaned from about 411 GB free to about 587 GB free by deleting
unused Docker AI images, build cache, unused Docker volumes, old journals and
the previous temporary download VM. Do not touch the active catalog assets or
Windows profile volume while working.

## Final acceptance

- All five manifests are complete and payload hashes are deterministic.
- Final combined image passes `qemu-img check`.
- New SHA sidecar and configuration are consistent.
- Image is present with matching SHA on every rig.
- Catalog serves all 11 titles on every rig without heartbeat flapping.
- Each new title is launched through Steam on each rig, process is observed in
  the correct Windows user/session, captures correctly, closes cleanly and
  returns to an accepted mining share.
- `READY` is set only for launch-qualified builds.
