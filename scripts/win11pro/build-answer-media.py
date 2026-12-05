#!/usr/bin/env python3
"""Build the private FAT answer disk for an unattended Windows 11 Pro image."""
from argparse import ArgumentParser
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import os
import secrets
import subprocess


ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "runtime/mtools/usr/bin"
if TOOLS.is_dir():
    os.environ["PATH"] = f"{TOOLS}:{os.environ['PATH']}"


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--password-file", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    password_file = args.password_file or args.output.with_suffix(".password")
    if password_file.exists():
        password = password_file.read_text().strip()
    else:
        password = "A9!" + secrets.token_hex(18)
        password_file.write_text(password + "\n")
        password_file.chmod(0o600)
    if len(password) < 12 or any(character in password for character in "<>&'\""):
        raise SystemExit("Invalid builder password")

    firstboot = (
        "$ErrorActionPreference='Stop';"
        "$root=(Get-Volume -FileSystemLabel 'PCGBUILD').DriveLetter+':';"
        "& (Join-Path $root 'FirstBoot.ps1')"
    )
    encoded = b64encode(firstboot.encode("utf-16le")).decode("ascii")
    answer = (ROOT / "scripts/win11pro/Autounattend.xml").read_text()
    answer = answer.replace("__BUILD_PASSWORD__", password)
    answer = answer.replace("__FIRSTBOOT_COMMAND__", encoded)
    (args.output.parent / "Autounattend.xml").write_text(answer)
    (args.output.parent / "Autounattend.xml").chmod(0o600)
    (args.output.parent / "FirstBoot.ps1").write_bytes(
        (ROOT / "scripts/win11pro/FirstBoot.ps1").read_bytes())
    (args.output.parent / "FirstBoot.ps1").chmod(0o600)
    unattend_floppy = args.output.with_suffix(".floppy")
    with unattend_floppy.open("wb") as target:
        target.truncate(1440 * 1024)
    subprocess.run(["mkfs.vfat", "-F", "12", "-n", "PCGUNATT",
                    str(unattend_floppy), "1440"],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["mcopy", "-i", str(unattend_floppy),
                    str(args.output.parent / "Autounattend.xml"), "::/"], check=True)
    unattend_floppy.chmod(0o600)

    manifest = ROOT / "runtime/windows-packages/packages.json"
    firstboot_path = args.output.parent / "FirstBoot.ps1"
    firstboot_path.write_text(
        firstboot_path.read_text().replace(
            "__PACKAGE_MANIFEST_SHA256__",
            sha256(manifest.read_bytes()).hexdigest()))

    if args.output.exists():
        args.output.unlink()
    with args.output.open("wb") as target:
        target.truncate(4 * 1024**3)
    # WinPE enumerates a partitioned USB disk reliably; a bare FAT superfloppy
    # is visible as a disk but receives no volume letter.
    subprocess.run(["sfdisk", str(args.output)], check=True, text=True, input=(
        "label: dos\n"
        "start=2048, type=c, bootable\n"
    ))
    subprocess.run(["mkfs.vfat", "-F", "32", "-n", "PCGBUILD",
                    "--offset=2048", str(args.output)],
                   check=True, stdout=subprocess.DEVNULL)
    partition = f"{args.output}@@1M"
    for directory in ("guest", "guest/windows", "packages"):
        subprocess.run(["mmd", "-i", partition, f"::/{directory}"], check=True)
    subprocess.run(["mcopy", "-i", partition,
                    str(args.output.parent / "Autounattend.xml"), "::/"], check=True)
    subprocess.run(["mcopy", "-i", partition,
                    str(firstboot_path), "::/"], check=True)
    args.output.chmod(0o600)
    for source in sorted((ROOT / "guest/windows").iterdir()):
        if source.is_file():
            subprocess.run(["mcopy", "-i", partition, str(source),
                            "::/guest/windows/"], check=True)
    for source in sorted((ROOT / "runtime/windows-packages").iterdir()):
        if source.is_file():
            subprocess.run(["mcopy", "-i", partition, str(source),
                            "::/packages/"], check=True)
    print(args.output)
    print(password_file)


if __name__ == "__main__":
    main()
