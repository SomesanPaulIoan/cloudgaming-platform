#!/usr/bin/env bash
# Build a compact standalone golden image without changing the source.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 3 && $3 =~ ^(1[4-9]|2[0-9]|3[0-1])$ ]]
source_image=$(realpath -e -- "$1")
workspace=$(realpath -e -- "$2")
target_bytes=$(( $3 * 1024**3 ))
[[ -f $source_image && $(stat -c '%u:%a' "$source_image") == 0:444 ]]
[[ $(stat -c '%u:%a' "$workspace") == 0:700 ]]
[[ ! -e $workspace/golden.qcow2 && ! -L $workspace/golden.qcow2 ]]
exec 9>/run/lock/pcg-compact-golden.lock
flock -n 9
source_bytes=$(qemu-img info --output=json "$source_image" | python3 -c '
import json, sys
info = json.load(sys.stdin)
if info["format"] != "qcow2" or info.get("backing-filename"):
    raise SystemExit("Expected standalone QCOW2")
print(info["virtual-size"])
')
read -r total free < <(df --output=size,avail -B1 "$workspace" | tail -1)
(( source_bytes > target_bytes && free >= total / 5 + 16 * 1024**3 + source_bytes + target_bytes ))

scratch=$(mktemp -d "$workspace/.compact.XXXXXXXX")
raw=$scratch/source.raw
loop=
cleanup() {
    if [[ -n $loop ]]; then losetup -d "$loop" || return; fi
    for file in "$raw" "$scratch/layout" "$scratch/compact.qcow2"; do
        if [[ -e $file ]]; then unlink "$file"; fi
    done
    rmdir "$scratch"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

qemu-img convert -f qcow2 -O raw "$source_image" "$raw"
loop=$(losetup --find --show --partscan "$raw")
udevadm settle --timeout=10
root=${loop}p1
[[ $(blkid -s TYPE -o value "$root") == ext4 ]]
[[ $(blkid -s LABEL -o value "$root") == cloudimg-rootfs ]]
sfdisk --dump "$loop" > "$scratch/layout"
root_sectors=$(python3 - "$scratch/layout" "$root" "$target_bytes" <<'PY'
from pathlib import Path
import re
import sys

layout, root, target = sys.argv[1:]
file = Path(layout)
lines = file.read_text().splitlines()
if "label: gpt" not in lines or "sector-size: 512" not in lines:
    raise SystemExit("Expected GPT with 512-byte sectors")
partitions = []
for index, line in enumerate(lines):
    match = re.fullmatch(r"([^ ]+)\s+: start=\s*(\d+), size=\s*(\d+),.*", line)
    if match:
        name, start, size = match.groups()
        partitions.append((index, name, int(start), int(size)))
(index, _, start, size), = (part for part in partitions if part[1] == root)
if not all(other_start + other_size <= start for _, name, other_start, other_size in partitions if name != root):
    raise SystemExit("Root must be the last partition")
# Keep 1 MiB at the end for GPT and partition alignment.
sectors = int(target) // 512 - 2048 - start
if not 0 < sectors < size:
    raise SystemExit("Target disk cannot contain a compact root partition")
lines[index] = re.sub(r"size=\s*\d+", f"size={sectors}", lines[index], count=1)
file.write_text("\n".join(line for line in lines if not line.startswith(("device:", "last-lba:"))) + "\n")
print(sectors)
PY
)
# Keep 8 MiB between the filesystem end and partition end.
root_kib=$(( root_sectors / 2 - 8192 ))
check_rc=0
e2fsck -fy "$root" || check_rc=$?
(( check_rc <= 1 ))
resize2fs "$root" "${root_kib}K"
e2fsck -fn "$root"
losetup -d "$loop"
loop=
[[ -z $(losetup --associated "$raw") ]]
truncate -s "$target_bytes" "$raw"
sfdisk --force --no-reread --no-tell-kernel --wipe never --wipe-partitions never "$raw" < "$scratch/layout"
sgdisk --verify "$raw"
loop=$(losetup --find --show --read-only --partscan "$raw")
udevadm settle --timeout=10
e2fsck -fn "${loop}p1"
losetup -d "$loop"
loop=
qemu-img convert -m 8 -f raw -O qcow2 -c -o compression_type=zstd "$raw" "$scratch/compact.qcow2"
qemu-img check "$scratch/compact.qcow2"
chmod 0444 "$scratch/compact.qcow2"
ln "$scratch/compact.qcow2" "$workspace/golden.qcow2"
printf '%s\n' "$workspace/golden.qcow2"
