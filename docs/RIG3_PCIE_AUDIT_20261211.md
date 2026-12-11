# Rig 3 PCIe Topology Audit — 2026-12-11

Read-only evidence gathering on `paul-ioan-somesan-rig-ai-3`
(Tailscale `100.123.210.104`, kernel `6.8.0-155-generic`). No driver, IOMMU,
mining or scheduler state was changed.

## Inventory result

Rig 3 now has **6 physical RTX 5080 GPUs**. The previous 5 were
`01`, `41`, `42`, `81`, `c1`; the newly installed card is **`43:00.0`**.
Installing it did **not** change the existing BDF/UUID mappings — it added a
new BDF next to `42:00.0`.

## GPU table

| Slot | BDF | GPU UUID | Driver | Link width (LnkSta) | Link speed (LnkSta) | LnkCap | IOMMU group | Audio fn | FLReset |
|---|---|---|---|---|---|---|---|---|---|
| 01 | 0000:01:00.0 | GPU-15f5fa6c-2058-17c3-89f8-dc2075380927 | vfio-pci | x16 | 8 GT/s (Gen3) | 32 GT/s x16 | 47 | 01:00.1 | DevCap+ |
| 41 | 0000:41:00.0 | GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d | vfio-pci | x16 | 8 GT/s (Gen3) | 32 GT/s x16 | 30 | 41:00.1 | DevCap+ |
| 42 | 0000:42:00.0 | GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f | nvidia | x8 (downgraded) | 8 GT/s (Gen3) | 32 GT/s x16 | **32 (shared)** | 42:00.1 | DevCap+ |
| 43 (new) | 0000:43:00.0 | GPU-8473b220-75da-33f4-79f5-a1c442d95226 | nvidia | x8 (downgraded) | 8 GT/s (Gen3) | 32 GT/s x16 | **32 (shared)** | 43:00.1 | DevCap+ |
| 81 | 0000:81:00.0 | GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03 | vfio-pci | x8 (downgraded) | 8 GT/s (Gen3) | 32 GT/s x16 | 15 | 81:00.1 | DevCap+ |
| c1 | 0000:c1:00.0 | GPU-8939991c-0fdf-e964-83bb-0350e4382890 | vfio-pci | x8 (downgraded) | 8 GT/s (Gen3) | 32 GT/s x16 | 0 | c1:00.1 | DevCap+ |

All devices report Gen5 x16 capability (`LnkCap Speed 32GT/s, Width x16`) and
`FLReset+` in DevCap (FLR capable; control disabled by default).

## Bifurcated slot

The bifurcated x16 -> x8/x8 slot hosts exactly **`42:00.0` and `43:00.0`**:

```text
+-[0000:40] Root Complex
    +-03.1-[42] 42:00.0 GPU + 42:00.1 Audio
    +-03.2-[43] 43:00.0 GPU + 43:00.1 Audio
```

Both report `LnkSta Width x8 (downgraded)` at `8 GT/s`.

## IOMMU isolation — decisive finding

The two bifurcated GPUs share **one IOMMU group (32)**:

```text
group 32 = 0000:40:03.0, 0000:40:03.1, 0000:40:03.2,
           0000:42:00.0, 0000:42:00.1,
           0000:43:00.0, 0000:43:00.1
```

The root complex does not expose ACS isolation for these ports, so the group
cannot be split without an ACS override (which the founder policy forbids).
Consequently `42` and `43` **cannot be assigned independently** to separate
VMs. They can only be kept together on the host (mining) or passed together to
a single VM.

The other four GPUs are each isolated in their own group:
`01`=47, `41`=30, `81`=15, `c1`=0 (with only their own audio + root port).

## Reset / AER

- FLReset is advertised by every GPU (DevCap `FLReset+`), control disabled by
  default; no bus-reset domain issues observed.
- Firmware `_OSC` does not grant AER/LTR/DPC
  (`platform does not support [SHPCHotplug AER LTR DPC]`). No AER/PCIe errors
  are present in the kernel log since boot.

## Mining state

Both host GPUs mine in separate containers and are stable:

- `pearl-gpu-42`: GPU 42, 100% util, ~229 T/s, 70 C.
- `pearl-gpu-43`: GPU 43, 100% util, ~229 T/s, 74 C.
- Both emit `event=submit.ack accepted=true` (latest accepted shares at
  09:07:25 UTC for 43 and 09:01:24 UTC for 42), RTT ~288-301 ms.
- No `canary_mismatch`, `commitment_mismatch`, `adapter_fault` or
  `a_tree_cpu_mismatch` in the latest fused-health lines.

## Policy recommendation (Varianta B)

Because the bifurcated pair shares IOMMU group 32 without ACS, the preferred
Varianta A (one mining-only + one flexible) is **not safely achievable**
without weakening hardware isolation.

Apply Varianta B:

- `0000:42:00.0` -> `MINING_ONLY`
- `0000:43:00.0` -> `MINING_ONLY`
- Both must never be offered for gaming or reservations.

Gaming-eligible Rig 3 GPUs remain `01`, `41`, `81`, `c1` (4 total).

Fleet-wide that yields **18 gaming-eligible + 2 mining-only**:

| Rig | Gaming eligible | Mining-only |
|---|---|---|
| Rig 1 | 4 | 0 |
| Rig 2 | 5 | 0 |
| Rig 3 | 4 | 2 (42, 43) |
| Rig 4 | 5 | 0 |
| **Total** | **18** | **2** |

This matches the founder's expected Varianta B outcome. Do not activate an ACS
override; keep both GPUs host-bound to the `nvidia` driver and the existing
`pearl-gpu-42` / `pearl-gpu-43` miners.

## Stable identity mapping

Use UUID + BDF (not `nvidia-smi` index) for persistent mapping:

```text
rig3 01 0000:01:00.0 GPU-15f5fa6c-2058-17c3-89f8-dc2075380927 gaming
rig3 41 0000:41:00.0 GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d gaming
rig3 42 0000:42:00.0 GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f mining_only
rig3 43 0000:43:00.0 GPU-8473b220-75da-33f4-79f5-a1c442d95226 mining_only (new)
rig3 81 0000:81:00.0 GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03 gaming
rig3 c1 0000:c1:00.0 GPU-8939991c-0fdf-e964-83bb-0350e4382890 gaming
```
