#!/bin/bash
# Offline, byte-verified copy to a dedicated backup mount.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 2 && $1 =~ ^[1-9][0-9]{0,18}$ ]]
source="/var/lib/libvirt/images/gaming-pilot/machines/$1.qcow2"
destination=$(realpath -e -- "$2")
[[ -f $source && ! -L $source && -d $destination ]]
source_mount=$(findmnt -n -o SOURCE --target "$source")
backup_mount=$(findmnt -n -o SOURCE --target "$destination")
if [[ -z $backup_mount || $backup_mount == "$source_mount" ]]; then
    printf 'Selectează o destinație de backup pe un volum separat.\n' >&2
    exit 1
fi
exec 9>/run/lock/private-cloud-gaming-network.lock
if ! flock -n 9; then
    printf 'Workerul configurează sau folosește o VM. Încearcă după închiderea sesiunii.\n' >&2
    exit 1
fi
domains=$(virsh -c qemu:///system list --name)
[[ -z $domains ]]
archive="machine-$1-$(date -u +%Y%m%dT%H%M%SZ).qcow2"
draft=$(mktemp "$destination/.pcg-backup.XXXXXXXX")
trap 'unlink "$draft" 2>/dev/null || true' EXIT
qemu-img convert -f qcow2 -O qcow2 "$source" "$draft"
qemu-img check -f qcow2 "$draft"
qemu-img compare -f qcow2 -F qcow2 "$source" "$draft"
sync -f "$draft"
mv -T -- "$draft" "$destination/$archive"
printf '%s\n' "$destination/$archive"
