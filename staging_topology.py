"""Reviewed GPU identities for staging. Production allocation is independent."""
from dataclasses import dataclass


@dataclass(frozen=True)
class PciSlot:
    uuid: str
    group: int
    bridge: str | None = None
    quarantine_reason: str | None = None

    def members(self, bdf):
        endpoints = {bdf, bdf[:-1] + "1"}
        if self.bridge:
            endpoints.update({self.bridge + ".0", self.bridge + ".1"})
        return endpoints


RIG_SLOTS = {
    "rig1": {
        "0000:17:00.0": PciSlot("GPU-c4883078-f9cb-def5-46a3-559bfc229111", 7),
        "0000:65:00.0": PciSlot("GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd", 5),
        "0000:b3:00.0": PciSlot("GPU-3dd0c76b-d954-4dc9-7b87-1b2384b322ae", 2),
        "0000:b4:00.0": PciSlot("GPU-efdf3787-4161-781d-77eb-2a325347a6bd", 3),
    },
    "rig2": {
        "0000:01:00.0": PciSlot("GPU-1ec8e934-9f53-ad06-d20c-20b151963b46", 49, "0000:00:01"),
        "0000:81:00.0": PciSlot("GPU-4d894d9b-859c-f833-0513-6f42e8c491be", 13, "0000:80:01"),
        "0000:82:00.0": PciSlot("GPU-26bda789-6e57-3c63-21b5-e09b564a35ca", 15, "0000:80:03"),
        "0000:c1:00.0": PciSlot("GPU-06177836-e3bb-94f3-4a27-93c4de292fe6", 0, "0000:c0:01"),
        "0000:c2:00.0": PciSlot("GPU-95d7455c-26bc-cbc8-90e6-0c6f79355311", 2, "0000:c0:03"),
    },
    "rig3": {
        "0000:01:00.0": PciSlot("GPU-15f5fa6c-2058-17c3-89f8-dc2075380927", 47, "0000:00:01"),
        "0000:41:00.0": PciSlot("GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d", 30, "0000:40:01"),
        "0000:42:00.0": PciSlot("GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f", 32, "0000:40:03"),
        "0000:81:00.0": PciSlot("GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03", 15, "0000:80:03"),
        "0000:c1:00.0": PciSlot("GPU-8939991c-0fdf-e964-83bb-0350e4382890", 0, "0000:c0:01"),
    },
    "rig4": {
        "0000:41:00.0": PciSlot("GPU-56ecb253-e236-149b-015c-315783c66531", 30, "0000:40:01"),
        "0000:81:00.0": PciSlot("GPU-bb8fe53c-aa4c-5a3d-ffa6-0377b25d678c", 15, "0000:80:03"),
        "0000:01:00.0": PciSlot("GPU-771d085f-6921-12e9-2f44-df31e78fdec8", 47, "0000:00:01"),
        "0000:42:00.0": PciSlot("GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a", 32, "0000:40:03"),
        "0000:c1:00.0": PciSlot("GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7", 0, "0000:c0:01"),
    },
}

WEBRTC_UDP_PORT_RANGES = {
    "rig1": (50000, 50999),
    "rig2": (51000, 51999),
    "rig3": (52000, 52999),
    "rig4": (53000, 53999),
}


def pci_blockers(pci_devices, bdf, slot, *, can_limit_reset=False, allow_boot=False):
    if slot.quarantine_reason:
        return [slot.quarantine_reason]
    device = pci_devices / bdf
    blockers = []
    try:
        group = (device / "iommu_group").resolve(strict=True)
        members = {entry.name for entry in (group / "devices").iterdir()}
        if group.name != str(slot.group) or members != slot.members(bdf):
            blockers.append("IOMMU topology changed")
        for address, driver in ((bdf, "nvidia"), (bdf[:-1] + "1", "snd_hda_intel")):
            path = pci_devices / address
            if (path / "driver").resolve().name != driver:
                blockers.append(f"{address} is not bound to {driver}")
            if (path / "iommu_group").resolve(strict=True) != group:
                blockers.append(f"{address} is outside the expected IOMMU group")
        if (device / "boot_vga").read_text().strip() != ("1" if allow_boot else "0"):
            blockers.append("host boot display")
        reset = (device / "reset_method").read_text().split()
        if reset != ["flr"] and not (can_limit_reset and reset == ["flr", "bus"]):
            blockers.append("reset is not restricted to FLR")
    except OSError as exc:
        blockers.append(f"PCI verification failed: {exc}")
    return blockers


RIG4_EGRESS_SUBNETS = {"41": 241, "81": 242, "01": 243, "42": 244, "c1": 245}

MULTI_VM_DISK_GIB = {"rig1": 32, "rig2": 24, "rig3": 16, "rig4": 32}
MULTI_VM_UPLINKS = {"rig1": "enp5s0", "rig2": "eno1", "rig3": "eno2", "rig4": "eno2"}


def session_media_port(rig, slot):
    return {"rig1": 50000, "rig2": 51000, "rig3": 52000, "rig4": 53000}[rig] + session_subnet(rig, slot) - 241


def session_subnet(rig, slot):
    if rig == "rig4":
        return RIG4_EGRESS_SUBNETS[slot]
    slots = tuple(bdf[5:7] for bdf in RIG_SLOTS[rig])
    return 241 + slots.index(slot)

# Restricted to the single Rig 4 QA slot. Changes to RAM/CPU are separate
# matrix columns, so the larger configurations are not the only comparisons.
QA_VM_PROFILES = {
    "8x16": (8, 16384),
    "32x64": (32, 65536),
    "8x32": (8, 32768),
    "12x16": (12, 16384),
    "12x32": (12, 32768),
    "16x32": (16, 32768),
    "16x48": (16, 49152),
    "24x48": (24, 49152),
}

# Per-direction added delay relative to the measured physical path.
QA_NETEM_PROFILES = {
    "add17": ("delay", "8.5ms"),
    "add27": ("delay", "13.5ms"),
    "add47": ("delay", "23.5ms"),
    "variable": ("delay", "8.5ms", "4ms", "distribution", "normal", "loss", "0.1%"),
}


# One controlled slot per alternate QA rig. Rig 4 keeps its existing QA pool.
QA_STREAM_TARGETS = {
    "rig1": ("17", "192.168.1.140", "86.125.131.3"),
    "rig2": ("01", "192.168.1.136", "86.125.131.3"),
    "rig3": ("01", "192.168.1.115", "86.125.131.3"),
}
