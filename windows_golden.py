"""Verify a reviewed, offline Windows QCOW2 and generate its release manifest."""
from argparse import ArgumentParser
from hashlib import file_digest
import json
from pathlib import Path
import re
import subprocess
import sys

from windows_image import verified_media


def inspect(path, approved_sha256):
    path = verified_media(path, approved_sha256)
    if path.stat().st_mode & 0o222:
        raise ValueError("Golden image must have no write permission")
    result = subprocess.run(["qemu-img", "info", "-f", "qcow2", "--output=json", str(path)],
                            check=True, capture_output=True, timeout=20)
    info = json.loads(result.stdout)
    specific = info.get("format-specific", {}).get("data", {})
    if (info.get("format") != "qcow2" or info.get("backing-filename")
            or specific.get("data-file") or info.get("encrypted") or info.get("snapshots")
            or specific.get("corrupt") or info.get("virtual-size", 0) < 64_000_000_000):
        raise ValueError("Expected a standalone Windows golden QCOW2")
    return info


def manifest(image, expected, image_version, windows_build, package_manifest):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", image_version):
        raise ValueError("Invalid image version")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,4}", windows_build):
        raise ValueError("Expected a specific Windows build")
    info = inspect(image, expected)
    with Path(package_manifest).open("rb") as source:
        package_digest = file_digest(source, "sha256").hexdigest()
    return {"image_version": image_version, "windows_build": windows_build,
            "image_sha256": expected.lower(), "virtual_bytes": info["virtual-size"],
            "package_manifest_sha256": package_digest, "approval": "qa-candidate"}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for argument in ("image", "expected", "image_version", "windows_build", "package_manifest"):
        parser.add_argument(argument)
    json.dump(manifest(**vars(parser.parse_args())), sys.stdout, indent=2)
    print()
