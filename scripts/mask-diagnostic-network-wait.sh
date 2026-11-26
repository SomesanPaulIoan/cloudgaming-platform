#!/bin/bash
# Modify only a fresh copy of a verified guest image, in a private mount namespace.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 2 ]]
base=$(realpath -e -- "$1")
work=$(realpath -e -- "$2")
[[ $base == /var/lib/libvirt/images/gaming-pilot/golden.qcow2 ||
   $base =~ ^/home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming/runtime/golden-build\.[A-Za-z0-9]{8}/golden\.qcow2$ ]]
[[ $work =~ ^/home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming/runtime/nbd-diagnostic\.[A-Za-z0-9]{8}$ ]]
[[ $(stat -c %a "$base") == 444 && ! -e $work/golden.qcow2 ]]
exec 9>/run/lock/pcg-diagnostic-nbd15.lock
flock -n 9
[[ -b /dev/nbd15 && ! -e /sys/block/nbd15/pid ]]
exec unshare --mount --propagation private bash -s -- "$base" "$work" <<'PATCH'
set -euo pipefail
base=$1
work=$2
cp --sparse=always --reflink=auto -- "$base" "$work/golden.qcow2"
chmod 0600 "$work/golden.qcow2"
fs=$(mktemp -d /var/tmp/pcg-guest-root.XXXXXXXX)
cleanup() {
    rc=$?
    if mountpoint -q "$fs"; then umount "$fs" || exit 1; fi
    if [[ ${connected:-0} == 1 ]]; then qemu-nbd --disconnect /dev/nbd15 || rc=1; fi
    rmdir -- "$fs"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
qemu-nbd --format=qcow2 --connect=/dev/nbd15 "$work/golden.qcow2"
connected=1
udevadm settle --timeout=8
dev=/dev/nbd15p1
[[ -b $dev && $(blkid -s TYPE -o value "$dev") == ext4 && $(blkid -s LABEL -o value "$dev") == cloudimg-rootfs ]]
mount -o nodev,nosuid,noexec "$dev" "$fs"
[[ -f $fs/etc/os-release && -d $fs/etc/systemd/system ]]
wait=$fs/etc/systemd/system/systemd-networkd-wait-online.service
[[ ! -e $wait && ! -L $wait ]]
ln -s /dev/null "$wait"
sync -f "$fs/etc/systemd/system"
umount "$fs"
qemu-nbd --disconnect /dev/nbd15
connected=0
qemu-img check "$work/golden.qcow2"
chmod 0444 "$work/golden.qcow2"
PATCH
