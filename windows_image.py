"""Build Windows installation artifacts offline, without starting a guest."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from uuid import uuid4
from xml.etree import ElementTree as ET

from multi_vm import WINDOWS_DISK_BYTES, windows_security
from windows_storage import guard_rig
from vm import Image, domain_xml

VERIFIED_MEDIA_CACHE = Path("/var/cache/cloudgaming-media")


def verified_media(path, expected):
    """Compare media with a SHA-256 obtained from its official publisher."""
    path = Path(path).resolve(strict=True)
    metadata = path.lstat()
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0
            or not re.fullmatch(r"[0-9a-fA-F]{64}", expected)):
        raise ValueError("Expected an ISO file and its publisher SHA-256")
    expected = expected.lower()
    cache = VERIFIED_MEDIA_CACHE / (
        sha256(str(path).encode()).hexdigest() + f".{expected}.json")
    identity = {
        "path": str(path), "expected": expected, "device": metadata.st_dev,
        "inode": metadata.st_ino, "size": metadata.st_size,
        "mtime_ns": metadata.st_mtime_ns, "ctime_ns": metadata.st_ctime_ns,
    }
    try:
        if cache.is_file() and cache.lstat().st_uid == 0 and not cache.lstat().st_mode & 0o077:
            if json.loads(cache.read_text()) == identity:
                return path
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    with path.open("rb") as source:
        if file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError(f"Media checksum mismatch: {path.name}")
    try:
        VERIFIED_MEDIA_CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
        if VERIFIED_MEDIA_CACHE.stat().st_uid != 0:
            raise PermissionError("Unexpected media cache owner")
        temporary = cache.with_suffix(".new")
        temporary.write_text(json.dumps(identity, sort_keys=True))
        temporary.chmod(0o600)
        os.replace(temporary, cache)
    except OSError:
        pass
    return path


def prepare_installer(workspace, install_iso, install_hash, virtio_iso, virtio_hash):
    """Create an isolated, networkless builder with an empty system disk."""
    guard_rig()
    install = verified_media(install_iso, install_hash)
    virtio = verified_media(virtio_iso, virtio_hash)
    workspace = Path(workspace).resolve(strict=True)
    disk_bytes = WINDOWS_DISK_BYTES
    usage = shutil.disk_usage(workspace)
    if usage.free < disk_bytes + install.stat().st_size + virtio.stat().st_size + usage.total // 5:
        raise ValueError("Insufficient free space for Windows builder and host reserve")

    # Copy the verified media into the private workspace so the source files
    # can be renamed or replaced by the operator without affecting installation.
    session = uuid4()
    path = workspace / str(session)
    path.mkdir(mode=0o700)
    try:
        disk = path / "windows.qcow2"
        subprocess.run(["qemu-img", "create", "-f", "qcow2", "-o", "preallocation=off", str(disk), str(disk_bytes)],
                       check=True, timeout=30, capture_output=True)
        copied = []
        for source, digest, name in ((install, install_hash, "install.iso"),
                                     (virtio, virtio_hash, "virtio.iso")):
            target = path / name
            shutil.copyfile(source, target)
            verified_media(target, digest)
            target.chmod(0o400)
            copied.append(target)
        root = ET.fromstring(domain_xml(session, Image("windows11", "11", disk), disk, None, []))
        windows_security(root, path)
        devices = root.find("devices")
        devices.find("./disk/boot").set("order", "2")
        devices.find("./video/model").set("type", "vga")
        ET.SubElement(devices, "graphics", type="vnc", listen="127.0.0.1", autoport="yes")
        for letter, source in zip(("a", "b"), copied):
            cdrom = ET.SubElement(devices, "disk", type="file", device="cdrom")
            ET.SubElement(cdrom, "driver", name="qemu", type="raw")
            ET.SubElement(cdrom, "source", file=str(source))
            ET.SubElement(cdrom, "target", dev="sd" + letter, bus="sata")
            ET.SubElement(cdrom, "readonly")
            if source == copied[0]:
                ET.SubElement(cdrom, "boot", order="1")
        definition = path / "domain.xml"
        definition.write_bytes(ET.tostring(root))
        return definition
    except BaseException:
        shutil.rmtree(path)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace")
    parser.add_argument("windows_iso")
    parser.add_argument("windows_sha256")
    parser.add_argument("virtio_iso")
    parser.add_argument("virtio_sha256")
    print(prepare_installer(*vars(parser.parse_args()).values()))
