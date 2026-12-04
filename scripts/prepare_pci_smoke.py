"""Prepare offline artifacts for the Rig 2 pilot without touching host drivers."""
import argparse
import os
import subprocess
from pathlib import Path
from uuid import uuid4

from vm import Image, domain_xml, functions, overlay


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("golden", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    base = args.golden.resolve(strict=True)
    if not base.is_relative_to(root / "runtime"):
        parser.error("Golden image must be in the project's private runtime")
    hardware = functions("0000:c1:00.0")
    session = uuid4()
    images = root / "runtime" / "pci-smoke"
    images.mkdir(mode=0o700, exist_ok=True)
    image = Image("ubuntu", "24.04", base)
    hypervisor = root / "runtime" / "hypervisor"
    os.environ["LD_LIBRARY_PATH"] = str(hypervisor / "usr/lib/x86_64-linux-gnu")
    disk = overlay(image, images, session, qemu_img=str(hypervisor / "usr/bin/qemu-img"))
    seed = disk.parent / "seed"
    seed.mkdir()
    (seed / "user-data").write_bytes((root / "guest/pci-smoke.user-data").read_bytes())
    (seed / "meta-data").write_text(f"instance-id: {session}\nlocal-hostname: gaming-pci-check\n")
    subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL",
         "--security-opt", "no-new-privileges", "--user", f"{os.getuid()}:{os.getgid()}",
         "--mount", f"type=bind,src={disk.parent},dst=/build", "--workdir", "/build",
         "private-cloud-gaming/qemu-builder:local", "genisoimage", "-quiet", "-output",
         "probe.iso", "-volid", "CIDATA", "-joliet", "-rock", "seed"],
        check=True, timeout=60,
    )
    xml = disk.parent / "domain.xml"
    xml.write_text(domain_xml(session, image, disk, None, hardware,
                              seed=disk.parent / "probe.iso") + "\n")
    print(xml)


if __name__ == "__main__":
    os.umask(0o077)
    main()
