#!/bin/bash
# Rig 2 private library import from a powered-off game installation.
set -euo pipefail
umask 077
[[ $EUID == 0 && $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]
exec 9>/run/lock/private-cloud-gaming-network.lock
flock -n 9
[[ -z $(virsh -c qemu:///system list --name) ]]
pilot=/var/lib/libvirt/images/gaming-pilot
appid=3240220
game='Grand Theft Auto V Enhanced'
source_disk="$pilot/machines/1.qcow2"
capacity=120
scratch=240000000000
if [[ $# != 0 ]]; then
    [[ $# == 2 && $1 == --legacy && $2 =~ ^network\.[A-Za-z0-9]{8}$ ]]
    appid=271590
    game='Grand Theft Auto V'
    source_disk="$pilot/$2/network.qcow2"
    [[ ! -L $source_disk && $(stat -c '%u:%a' "$source_disk") == 0:600 ]]
    capacity=160
    scratch=340000000000
fi
root="$pilot/library/$appid"
install -d -m 0755 "$root"
read -r total free < <(df -B1 --output=size,avail "$root" | tail -1)
((free - scratch >= total / 5))
work=$(mktemp -d "$root/.import.XXXXXXXX")
mkdir "$work/source" "$work/target"
connected=0
cleanup() {
    if mountpoint -q "$work/target"; then umount "$work/target"; fi
    if mountpoint -q "$work/source"; then umount "$work/source"; fi
    if ((connected)); then qemu-nbd -d /dev/nbd0; fi
}
trap cleanup EXIT
modprobe nbd max_part=16
[[ ! -e /sys/block/nbd0/pid ]]
qemu-nbd --read-only --connect=/dev/nbd0 "$source_disk"
connected=1
udevadm settle
mount -o ro,noload /dev/nbd0p1 "$work/source"
apps="$work/source/home/gaming/.steam/debian-installation/steamapps"
manifest="$apps/appmanifest_$appid.acf"
[[ -f $manifest && -d "$apps/common/$game" ]]
[[ $(awk '$1=="\"appid\"" {gsub(/"/,"",$2);print $2}' "$manifest") == "$appid" ]]
[[ $(awk '$1=="\"StateFlags\"" {gsub(/"/,"",$2);print $2}' "$manifest") == 4 ]]
build=$(awk '$1=="\"buildid\"" {gsub(/"/,"",$2);print $2}' "$manifest")
[[ $build =~ ^[0-9]+$ && ! -e "$root/$build" ]]
truncate -s "${capacity}G" "$work/game.raw"
mkfs.ext4 -q -L "PCG_GTA$appid" -m 0 "$work/game.raw"
mount -o loop,nodev,nosuid,noexec "$work/game.raw" "$work/target"
mkdir -p "$work/target/steamapps/common"
rsync -rt --no-links --chmod=D755,F644 "$apps/common/$game" "$work/target/steamapps/common/"
# Retain depot metadata and discard Steam account identifiers and user settings.
awk '
    /"LastOwner"|"LastPlayed"|"LauncherPath"/ {next}
    /^[[:space:]]*"(UserConfig|MountedConfig|SharedDepots)"[[:space:]]*$/ {skip=1;depth=0;next}
    skip {if ($0 ~ /{/) depth++; if ($0 ~ /}/ && --depth==0) skip=0; next}
    {print}
' "$manifest" >"$work/target/steamapps/appmanifest_$appid.acf"
rsync -rcni --delete --no-links -- "$apps/common/$game/" "$work/target/steamapps/common/$game/" >"$work/verification"
test ! -s "$work/verification"
install -d -m 0700 /var/lib/libvirt/images/gaming-pilot/save-import
prefix="$apps/compatdata/3240220/pfx/drive_c/users/steamuser/Documents/Rockstar Games/GTAV Enhanced/Profiles"
if [[ $appid == 3240220 && -d $prefix ]]; then
    import=$(mktemp -d /var/lib/libvirt/images/gaming-pilot/save-import/gta.XXXXXXXX)
    find "$prefix" -mindepth 2 -maxdepth 2 -type f -regextype posix-extended \
        -regex '.*/[0-9A-Fa-f]{8}/SGTA5[0-9]{4}(\.bak)?' -print0 |
      while IFS= read -r -d '' save; do
          relative=${save#"$prefix/"}
          install -D -m 0600 "$save" "$import/$relative"
      done
    printf 'Save staging: %s\n' "$import"
fi
if [[ $appid == 3240220 && -f $apps/compatdata/3240220/version ]]; then
    printf 'Proton prefix version: '; head -c 30 "$apps/compatdata/3240220/version"
    printf '\n'
fi
sync -f "$work/target"
umount "$work/target"
qemu-img convert -f raw -O qcow2 "$work/game.raw" "$work/base.qcow2"
qemu-img check "$work/base.qcow2"
chmod 0444 "$work/base.qcow2"
sha256sum "$work/base.qcow2" | awk '{print $1}' >"$work/sha256"
chmod 0444 "$work/sha256"
install -d -m 0755 "$work/publish"
mv "$work/base.qcow2" "$work/sha256" "$work/publish/"
mv -T "$work/publish" "$root/$build"
unlink "$work/game.raw"
du -h "$root/$build/base.qcow2"
printf 'Published %s/%s\n' "$root" "$build"
