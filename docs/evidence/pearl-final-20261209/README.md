# Final Pearl recovery audit — 2026-12-09 12:02 UTC

The final canary session was stopped normally and all audited seats returned to
the idle mining phase. The `CheckShare` receipt requires a fresh accepted share,
not merely a running miner.

| Rig | Slots accepted | Result |
|---|---:|---|
| Rig 1 | 4/4 | `MINER_SHARE_ACCEPTED` |
| Rig 2 | 5/5 | `MINER_SHARE_ACCEPTED` |
| Rig 3 | 5/5 | `MINER_SHARE_ACCEPTED` |
| Rig 4 | 5/5 | `MINER_SHARE_ACCEPTED` |
| Total | 19/19 | accepted |

Raw per-rig JSON lines are `rig1.jsonl`, `rig2.jsonl`, `rig3.jsonl` and
`rig4.jsonl`. No active customer session was reported before the audit.
