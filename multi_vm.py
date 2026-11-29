"""Offline admission and domain planning for a disposable multi-VM pilot.

This module cannot reserve real resources or launch guests. Its output must be
revalidated under the eventual worker's resource leases before use.
"""
from dataclasses import dataclass
from ipaddress import IPv4Network
from pathlib import Path
import re
from uuid import UUID

WINDOWS_DISK_BYTES = 80_000_000_000
from xml.etree import ElementTree as ET

from vm import Image, domain_xml, functions


@dataclass(frozen=True)
class Slot:
    gpu: str
    media_port: int
    media: IPv4Network
    egress: IPv4Network


@dataclass(frozen=True)
class Request:
    session: UUID
    slot: Slot
    vcpus: int = 4
    ram_mib: int = 16384
    storage_bytes: int | None = None
    guest: str = "ubuntu"
    media_mbps: int = 0

    def __post_init__(self):
        if self.storage_bytes is None:
            size = WINDOWS_DISK_BYTES if self.guest == "windows11" else 250_000_000_000
            object.__setattr__(self, "storage_bytes", size)


@dataclass(frozen=True)
class Budget:
    """Capacity left after host reserve and existing workloads."""
    vcpus: int
    ram_mib: int
    storage_bytes: int
    media_mbps: int = 0


@dataclass(frozen=True)
class Domain:
    request: Request
    pci_functions: tuple[str, ...]
    media_tap: str
    egress_tap: str
    xml: str


def windows_security(root, directory):
    firmware = root.find("./os/firmware")
    firmware.find("feature").set("enabled", "yes")
    ET.SubElement(firmware, "feature", enabled="yes", name="enrolled-keys")
    ET.SubElement(root.find("os"), "nvram").text = str(directory / "UEFI_VARS.fd")
    ET.SubElement(root.find("features"), "smm", state="on")
    tpm = ET.SubElement(root.find("devices"), "tpm", model="tpm-crb")
    ET.SubElement(tpm, "backend", type="emulator", version="2.0")


def windows_timing(root):
    features = root.find("features")
    hyperv = ET.SubElement(features, "hyperv", mode="custom")
    for name in ("vpindex", "synic", "stimer"):
        ET.SubElement(hyperv, name, state="on")
    clock = ET.SubElement(root, "clock", offset="localtime")
    ET.SubElement(clock, "timer", name="hypervclock", present="yes")
    ET.SubElement(clock, "timer", name="hpet", present="no")


def plan(requests, budget, backing, workspace, *, sysfs=Path("/sys/bus/pci/devices"), approved_boot_gpu=None):
    """Build domains using dedicated pre-created TAPs and per-session disks."""
    requests = tuple(requests)
    base = Path(backing).resolve()
    workspace = Path(workspace).resolve()
    if not requests:
        raise ValueError("At least one pilot session is required")
    for request in requests:
        if not isinstance(request.session, UUID) or min(request.ram_mib, request.vcpus, request.storage_bytes) <= 0:
            raise ValueError("Invalid session or VM budget")
        if request.guest not in {"ubuntu", "windows11"} or type(request.media_mbps) is not int or request.media_mbps < 0:
            raise ValueError("Invalid guest or media budget")
        if request.guest == "windows11" and (request.vcpus < 2 or request.ram_mib < 4096
                or request.storage_bytes < 64_000_000_000 or request.media_mbps == 0):
            raise ValueError("Windows profile requires CPU, RAM, storage and a media budget")
    for field in ("vcpus", "ram_mib", "storage_bytes", "media_mbps"):
        if sum(getattr(request, field) for request in requests) > getattr(budget, field):
            raise ValueError(f"Not enough {field} for the entire pilot")

    plans = []
    groups = set()
    identities = set()
    ports = set()
    networks = []
    for request in requests:
        slot = request.slot
        devices = tuple(functions(slot.gpu, sysfs, boot_approved=slot.gpu == approved_boot_gpu))
        group = (sysfs / slot.gpu / "iommu_group").resolve(strict=True)
        if group in groups or request.session in identities:
            raise ValueError("Duplicate session or PCI isolation group")
        groups.add(group)
        identities.add(request.session)

        if not 1024 <= slot.media_port <= 65535 or slot.media_port in ports:
            raise ValueError("Invalid or shared UDP port")
        ports.add(slot.media_port)
        for network in (slot.media, slot.egress):
            if (not isinstance(network, IPv4Network) or network.prefixlen != 30
                    or not network.subnet_of(IPv4Network("172.16.0.0/12"))
                    or any(network.overlaps(existing) for existing in networks)):
                raise ValueError("Expected a unique private /30 per TAP")
            networks.append(network)

        # PCI address (validated by functions()) is unique under the group guard.
        suffix = re.sub(r"[:.]", "", slot.gpu)
        media_tap, egress_tap = f"pm{suffix}", f"pe{suffix}"
        directory = workspace / str(request.session)
        image = Image(request.guest, "11" if request.guest == "windows11" else "24.04", base, ram_mib=request.ram_mib,
                      vcpus=request.vcpus, disk_bytes=request.storage_bytes)
        root = ET.fromstring(domain_xml(request.session, image, directory / "session.qcow2",
                                       None, devices, seed=directory / "browser.iso"
                                       if request.guest == "ubuntu" else None))
        attachments = root.find("devices")
        if request.guest == "windows11":
            windows_security(root, directory)
            windows_timing(root)
        # A future privileged launcher must bind VFIO explicitly after acquiring
        # the group lease and establishing the reset policy.
        for hostdev in attachments.findall("hostdev"):
            hostdev.set("managed", "no")
        for index, tap in enumerate((media_tap, egress_tap)):
            interface = ET.SubElement(attachments, "interface", type="ethernet")
            pci_bytes = ":".join(suffix[offset:offset + 2] for offset in range(0, 8, 2))
            ET.SubElement(interface, "mac", address=f"02:{pci_bytes}:{index:02x}")
            ET.SubElement(interface, "target", dev=tap, managed="no")
            ET.SubElement(interface, "model", type="virtio")
        ET.SubElement(ET.SubElement(attachments, "vsock", model="virtio"), "cid", auto="yes")
        plans.append(Domain(request, devices, media_tap, egress_tap, ET.tostring(root, encoding="unicode")))
    return tuple(plans)
