#!/bin/bash
# Export only the Steam updater's anonymous client payload from the clean builder.
set -euo pipefail
[[ $EUID == 0 && $# == 2 ]]
source_image=$(realpath "$1")
target=$(realpath "$2")
[[ -f $source_image && -d $target ]]
scratch=$(mktemp -d /var/tmp/pcg-steam-export.XXXXXXXX)
nbd=
mounted=0
cleanup() {
    if ((mounted)); then umount "$scratch/mount" || return; fi
    if [[ -n $nbd ]]; then qemu-nbd --disconnect "$nbd" >&2; fi
    rmdir "$scratch/mount" "$scratch"
}
mkdir "$scratch/mount"
trap cleanup EXIT
exec 9>/run/lock/pcg-steam-cache-export.lock
flock -x 9
for dev in /dev/nbd*; do
    [[ $dev =~ ^/dev/nbd[0-9]+$ && -b $dev ]] || continue
    [[ $(cat "/sys/class/block/${dev##*/}/size") == 0 ]] || continue
    if qemu-nbd --read-only --format=qcow2 --connect "$dev" "$source_image"; then
        nbd=$dev
        break
    fi
done
[[ -n $nbd ]]
udevadm settle --timeout=10
root=$(lsblk -nrpo NAME,FSTYPE "$nbd" | awk '$2=="ext4" {print $1; exit}')
[[ -b $root ]]
mount -t ext4 -o ro,noload,nosuid,nodev,noexec "$root" "$scratch/mount"
mounted=1
client="$scratch/mount/opt/pcg-steam-client"
[[ ! -e $client/config && ! -e $client/userdata && ! -e $client/steamapps ]]
for executable in steam.sh ubuntu12_32/steam ubuntu12_32/steam-runtime/{run,setup}.sh; do
    path="$client/$executable"
    [[ -f $path ]]
    (( 8#$(stat -Lc %a "$path") & 0111 ))
done
for manifest in steam_client_ubuntu12.installed steam_client_steamrt64.installed steam_client_steamrt64.manifest; do
    [[ -s $client/package/$manifest ]]
done
version=$(awk -F '"' '$2=="version" {print $4; exit}' "$client/package/steam_client_steamrt64.manifest")
[[ $version =~ ^[0-9]{10}$ && $(<"$client/.pcg-client-version") == "$version" ]]
size=$(du -sbl "$client" | cut -f1)
image="$target/steam-client-$version-r2.img"
[[ ! -e $image ]]
temporary=$(mktemp "$target/.steam-client.XXXXXXXX")
trap 'rm -f -- "$temporary"; cleanup' EXIT
truncate -s "$((size + size/4 + 128*1024*1024))" "$temporary"
mke2fs -q -F -t ext4 -m 0 -L PCG_STEAM_CLIENT -d "$client" "$temporary"
e2fsck -fn "$temporary" >&2
chmod 0444 "$temporary"
mv -T -- "$temporary" "$image"
printf '%s\n' "$image"
