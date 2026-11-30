"""Offline image and domain preparation. No device binding or VM execution."""
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID
from xml.etree import ElementTree as ET
from windows_storage import AUXILIARY_BYTES, host_reserve, qcow_measure

DISK_BYTES = 250_000_000_000


@dataclass(frozen=True)
class Image:
    os: str
    version: str
    backing: Path
    provisioning: str = "ubuntu-cloud-init"
    streaming: str = "sunshine"
    ram_mib: int = 16384
    vcpus: int = 4
    disk_bytes: int = DISK_BYTES


def validate_backing(image, qemu_img="qemu-img"):
    base = image.backing.resolve(strict=True)
    if not base.is_file() or base.stat().st_mode & 0o222:
        raise ValueError("Backing image must be a read-only regular file")
    result = subprocess.run([qemu_img, "info", "--output=json", str(base)],
                            text=True, capture_output=True, check=True, timeout=20)
    info = json.loads(result.stdout)
    if info["format"] != "qcow2" or info.get("backing-filename"):
        raise ValueError("Expected a standalone QCOW2 backing image")
    if info["virtual-size"] > image.disk_bytes:
        raise ValueError("Backing image is larger than the guest disk")
    return base


def overlay(image, directory, session: UUID, reserved_bytes=0, qemu_img="qemu-img"):
    directory = Path(directory).resolve(strict=True)
    disk = shutil.disk_usage(directory)
    windows = image.os == "windows11"
    reserve = host_reserve(disk.total, windows=windows)
    required = image.disk_bytes
    if windows:
        reserve += AUXILIARY_BYTES
        required = qcow_measure(image.disk_bytes, qemu_img)
    if disk.free - reserved_bytes - required < reserve:
        raise RuntimeError("Insufficient VM storage")
    base = validate_backing(image, qemu_img)
    work = directory / str(session)
    work.mkdir(mode=0o750)
    path = work / "session.qcow2"
    try:
        subprocess.run([qemu_img, "create", "-f", "qcow2", "-F", "qcow2", "-b", str(base),
                        str(path), str(image.disk_bytes)], check=True, timeout=30, capture_output=True)
    except BaseException:
        path.unlink(missing_ok=True)
        work.rmdir()
        raise
    return path


def functions(primary, sysfs=Path("/sys/bus/pci/devices"), *, boot_approved=False):
    if not re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.0", primary):
        raise ValueError("Invalid PCI address")
    device = sysfs / primary
    if (device / "boot_vga").read_text().strip() != ("1" if boot_approved else "0"):
        raise ValueError("Boot display is ineligible")
    if "flr" not in (device / "reset_method").read_text().split():
        raise ValueError("Explicit FLR capability required")
    own = {p.name for p in sysfs.glob(primary[:-1] + "*")}
    group = {p.name for p in (device / "iommu_group/devices").iterdir()}
    if not own <= group or not {primary, primary[:-1] + "1"} <= own:
        raise ValueError("PCI functions are missing or split across groups")
    if any((sysfs / name / "class").read_text().strip() not in {"0x060000", "0x060400"}
           for name in group - own):
        raise ValueError("Unrelated endpoint in IOMMU group")
    if any((sysfs / name / "vendor").read_text().strip() != "0x10de" for name in own):
        raise ValueError("Unexpected PCI vendor")
    return sorted(own)


def domain_xml(session: UUID, image, disk, isolated_network, gpu_functions, *, seed=None):
    root = ET.Element("domain", type="kvm")
    ET.SubElement(root, "name").text = "gaming-" + str(session)
    ET.SubElement(root, "uuid").text = str(session)
    ET.SubElement(root, "memory", unit="MiB").text = str(image.ram_mib)
    ET.SubElement(root, "vcpu").text = str(image.vcpus)
    os = ET.SubElement(root, "os", firmware="efi")
    ET.SubElement(os, "type", arch="x86_64", machine="q35").text = "hvm"
    firmware = ET.SubElement(os, "firmware")
    ET.SubElement(firmware, "feature", enabled="no", name="secure-boot")
    features = ET.SubElement(root, "features")
    ET.SubElement(features, "acpi")
    ET.SubElement(features, "apic")
    ET.SubElement(root, "cpu", mode="host-passthrough")
    devices = ET.SubElement(root, "devices")
    drive = ET.SubElement(devices, "disk", type="file", device="disk")
    ET.SubElement(drive, "driver", name="qemu", type="qcow2")
    ET.SubElement(drive, "source", file=str(disk))
    ET.SubElement(drive, "target", dev="vda", bus="virtio")
    ET.SubElement(drive, "boot", order="1")
    if seed is not None:
        cdrom = ET.SubElement(devices, "disk", type="file", device="cdrom")
        ET.SubElement(cdrom, "driver", name="qemu", type="raw")
        ET.SubElement(cdrom, "source", file=str(seed))
        ET.SubElement(cdrom, "target", dev="sda", bus="sata")
        ET.SubElement(cdrom, "readonly")
    if isolated_network is not None:
        interface = ET.SubElement(devices, "interface", type="network")
        ET.SubElement(interface, "source", network=isolated_network)
        ET.SubElement(interface, "model", type="virtio")
    console = ET.SubElement(devices, "console", type="pty")
    ET.SubElement(console, "target", type="serial", port="0")
    channel = ET.SubElement(devices, "channel", type="unix")
    ET.SubElement(channel, "target", type="virtio", name="org.qemu.guest_agent.0")
    ET.SubElement(ET.SubElement(devices, "video"), "model", type="none")
    for bdf in gpu_functions:
        pci = ET.SubElement(devices, "hostdev", mode="subsystem", type="pci", managed="yes")
        domain, bus, slot, function = re.split("[:.]", bdf)
        ET.SubElement(ET.SubElement(pci, "source"), "address",
                      domain="0x"+domain, bus="0x"+bus, slot="0x"+slot, function="0x"+function)
    return ET.tostring(root, encoding="unicode")
