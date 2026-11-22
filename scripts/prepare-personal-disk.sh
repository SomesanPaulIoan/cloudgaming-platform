#!/bin/bash
# Create a standalone disk for a trusted account ID. Existing disks are reused.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 1 && $1 =~ ^[1-9][0-9]{0,18}$ ]]
pilot=/var/lib/libvirt/images/gaming-pilot
storage="$pilot/machines"
install -d -o root -g root -m 0711 "$storage"
exec 8>/run/lock/private-cloud-gaming-disks.lock
flock 8
disk="$storage/$1.qcow2"
if [[ ! -e $disk ]]; then
    capacity=400000000000
    read -r total free < <(df -B1 --output=size,avail "$storage" | tail -1)
    if ((free - capacity - 1000000000 < total / 5)); then
        printf 'Spațiu insuficient pentru discul persistent de 400 GB.\n' >&2
        exit 1
    fi
    draft=$(mktemp "$storage/.disk.XXXXXXXX")
    trap 'unlink "$draft" 2>/dev/null || true' EXIT
    qemu-img convert -f qcow2 -O qcow2 "$pilot/golden.qcow2" "$draft" >&2
    qemu-img resize -f qcow2 --preallocation=falloc "$draft" "$capacity" >&2
    chmod 0600 "$draft"
    mv -T -- "$draft" "$disk"
fi
[[ -f $disk && ! -L $disk ]]
printf '%s\n' "$disk"
