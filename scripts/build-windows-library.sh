#!/bin/bash
# Build an offline Windows game volume from the existing read-only Steam depots.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $(hostname -s) =~ ^paul-ioan-somesan-rig-ai-[123]$ ]]
root=/var/lib/libvirt/images/gaming-pilot/library
case ${2:-both} in
  both) capacity=250; builds=(3240220:25971420 271590:24129523) ;;
  enhanced) capacity=112; builds=(3240220:25971420) ;;
  *) printf 'Expected profile both or enhanced.\n' >&2; exit 2 ;;
esac
destination=$(realpath -e "$1")
[[ $destination =~ ^/var/lib/libvirt/images/pcg-windows-library\.[A-Za-z0-9]{8}$ ]]
[[ $(stat -c '%u:%a' "$destination") = 0:700 ]]
output=$destination/base.qcow2
[[ ! -e $output && ! -e $destination/manifest.sha256 ]]
free=$(df -B1 --output=avail "$destination" | tail -1)
total=$(df -B1 --output=size "$destination" | tail -1)
# Keep the existing host and workload reserve independently of QCOW sparsity.
((free - total / 5 >= (capacity + 2) * 1024**3))
srcmnt=$destination/source
dstmnt=$destination/target
mkdir "$srcmnt" "$dstmnt"
exec 9>/run/lock/pcg-windows-library-build.lock
flock -n 9
if [[ ! -d /sys/module/nbd ]]; then modprobe nbd max_part=16 nbds_max=16; fi
udevadm settle
for n in 13 14; do
  [[ ! -e /sys/block/nbd$n/pid && $(cat /sys/block/nbd$n/size) = 0 ]]
done
src_connected=0
dst_connected=0
cleanup() {
  if mountpoint -q "$srcmnt"; then umount "$srcmnt"; fi
  if mountpoint -q "$dstmnt"; then umount "$dstmnt"; fi
  if ((src_connected)); then qemu-nbd --disconnect /dev/nbd13; fi
  if ((dst_connected)); then qemu-nbd --disconnect /dev/nbd14; fi
}
trap cleanup EXIT
qemu-img create -f qcow2 "$output" "${capacity}G"
qemu-nbd --connect=/dev/nbd14 "$output"
dst_connected=1
printf 'label:gpt\nstart=2048,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n' |
  sfdisk /dev/nbd14
udevadm settle
test -b /dev/nbd14p1
mkfs.ntfs -F -Q -L PCG-WIN-GAMES /dev/nbd14p1
ntfs-3g -o nodev,nosuid,noexec /dev/nbd14p1 "$dstmnt"
mkdir -p "$dstmnt/SteamLibrary/steamapps/common"
for pair in "${builds[@]}"; do
  app=${pair%:*}
  build=${pair#*:}
  qemu-nbd --read-only --connect=/dev/nbd13 "$root/$app/$build/base.qcow2"
  src_connected=1
  mount -t ext4 -o ro,noload,nodev,nosuid,noexec /dev/nbd13 "$srcmnt"
  source=$srcmnt/steamapps
  target=$dstmnt/SteamLibrary/steamapps
  mapfile -d '' -t games < <(find "$source/common" -mindepth 1 -maxdepth 1 -type d -print0)
  [[ ${#games[@]} = 1 ]]
  game=${games[0]##*/}
  game_manifest=$source/appmanifest_$app.acf
  grep -Eq '"appid"[[:space:]]+"'${app}'"' "$game_manifest"
  grep -Eq '"buildid"[[:space:]]+"'${build}'"' "$game_manifest"
  [[ -n $(find "$source/common/$game" -maxdepth 1 -type f -iname '*.exe' -print -quit) ]]
  rsync -rt --no-links -- "$source/common/$game/" "$target/common/$game/"
  install -m 0644 "$game_manifest" "$target/appmanifest_$app.acf"
  rsync -rcni --no-links -- "$source/common/$game/" "$target/common/$game/" >"$destination/$app.verification"
  [[ ! -s $destination/$app.verification ]]
  cmp "$game_manifest" "$target/appmanifest_$app.acf"
  sync -f "$dstmnt"
  umount "$srcmnt"
  qemu-nbd --disconnect /dev/nbd13
  src_connected=0
  printf 'Verified Windows payload %s build %s\n' "$app" "$build"
done
umount "$dstmnt"
ntfsfix --no-action /dev/nbd14p1
qemu-nbd --disconnect /dev/nbd14
dst_connected=0
qemu-img check "$output"
chmod 0444 "$output"
(cd "$destination"; sha256sum base.qcow2 > manifest.sha256.tmp; mv manifest.sha256.tmp manifest.sha256)
