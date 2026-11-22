#!/bin/bash
# Verify a replicated build and publish a root-owned immutable libvirt backing.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 3 && $3 =~ ^[a-f0-9]{64}$ ]]
app=$1 build=$2 expected=$3
case "$app/$build" in
    3240220/25971420|271590/24129523) ;;
    *) exit 2 ;;
esac
operator=$(hostname -s)
[[ $operator =~ ^pilot-ioan-somesan-rig-ai-[134]$ ]]
source="/home/$operator/.cloudgaming-game-library/$app/$build"
root="/var/lib/libvirt/images/gaming-pilot/library/$app"
dest="$root/$build"
for path in "$source/base.qcow2" "$source/sha256"; do
    [[ -f $path && ! -L $path ]]
done
[[ $(cat "$source/sha256") == "$expected" ]]
install -d -m 0755 "$root"
exec 9>"$root/.publish.lock"
flock -n 9
if [[ -f $dest/base.qcow2 && ! -L $dest/base.qcow2 ]]; then
    [[ $(stat -c '%u:%a' "$dest/base.qcow2") == 0:444 ]]
    (cd "$dest"; printf '%s  base.qcow2\n' "$expected" | sha256sum -c)
    exit
fi
[[ ! -e $dest && ! -L $dest ]]
size=$(stat -c '%s' "$source/base.qcow2")
read -r total free < <(df -B1 --output=size,avail "$root" | tail -1)
((free - size >= total / 5))
temporary=$(mktemp -d "$root/.publish.$build.XXXXXXXX")
# Use CoW when available. Keep the verified staging copy intact during import.
ionice -c2 -n6 nice -n 10 cp --reflink=auto --sparse=always -- "$source/base.qcow2" "$temporary/base.qcow2"
(
    cd "$temporary"
    printf '%s  base.qcow2\n' "$expected" | ionice -c2 -n6 nice -n 10 sha256sum -c
    ionice -c2 -n6 nice -n 10 qemu-img check base.qcow2
    qemu-img info --output=json base.qcow2 | python3 -c 'import json,sys;p=json.load(sys.stdin);assert p["format"]=="qcow2" and "backing-filename" not in p'
    printf '%s\n' "$expected" >sha256
    chmod 0444 base.qcow2 sha256
)
chmod 0755 "$temporary"
mv -T -- "$temporary" "$dest"
echo "Immutable GTA backing ready for a VM test: $dest"
