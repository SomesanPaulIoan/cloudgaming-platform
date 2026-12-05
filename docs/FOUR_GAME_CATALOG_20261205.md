# Four-game Windows catalog — 2026-12-05

## Verified

- All 19 permanent Windows 11 Pro slots are `idle`.
- All 19 advertise the full six-title catalog and have a fresh heartbeat.
- Every slot confirmed `MINER_SHARE_ACCEPTED` after its rolling restart.
- The authenticated game library returns 24 entries: six titles on each of
  Rig 1, Rig 2, Rig 3 and Rig 4.
- GTA V Legacy, Red Dead Redemption 2, Hogwarts Legacy and Cyberpunk 2077
  were mounted on the canary with matching Steam manifests, executable
  SHA-256 values and Steam library registration.
- `game_library_builds` contains four verified rows for every rig.
- The public menu was rendered with the official Steam library covers for
  AppIDs `1174180`, `990080` and `1091500`.

Runtime release on all hosts:

```text
/opt/cloudgaming-windows-all-20261205T2100Z
SHA256SUMS 98f326b665c0fa97bbf7ebbea55bee306efb31f6daf2167dea5398d364cfafda
```

## Remaining blocker

A real customer lease reaches `BOOTING_VM`, but Windows authentication of the
portable `pcg-client` profile returns to `LogonUI` with
`session-4-token-error-1008`. The profile, registry hive and portable disk load
successfully, but Windows does not yield the interactive console token.

Tests with USB, NVMe, repaired user shell folders and managed shell policies
did not produce a stable customer console. Those experimental reboot/shell
paths were not deployed. All 19 hosts were restored to the healthy `2100Z`
runtime and remain available with mining and catalog discovery active.

Until the console-token issue is fixed, the titles must not be marked
`READY` in `game_library_builds`; they remain `INSTALLED`.
