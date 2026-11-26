#!/bin/bash
# Run before Steam first starts on the clean guest under test.
set -euo pipefail
[[ $EUID == 0 && ( $# == 0 || ( $# == 1 && $1 =~ ^(3240220|271590)$ ) ) ]]
appid=${1:-3240220}
systemd-detect-virt --quiet --vm
label=PCG_GTA$appid
device=$(blkid -L "$label")
[[ -b $device ]]
install -d -m 0755 /mnt/pcg-games
readonly=$(blockdev --getro "$device")
if [[ -e /run/browser-seed/isolated-multivm && $readonly != 1 ]]; then
    echo "Multi-VM requires a read-only game backing device" >&2
    exit 1
fi
if [[ $readonly == 1 ]]; then
    # All changes, including Proton prefixes and manifests, consume the
    # session's private system disk. QEMU also enforces read-only access.
    lower=/mnt/pcg-games-base
    private=/var/lib/pcg-game-overlay
    install -d -m 0755 "$lower"
    install -d -m 0700 "$private" "$private/upper" "$private/work"
    mount -t ext4 -o ro,noload,nodev,nosuid "$device" "$lower"
    mount -t overlay -o "nodev,nosuid,metacopy=on,lowerdir=$lower,upperdir=$private/upper,workdir=$private/work"         overlay /mnt/pcg-games
else
    mount -o nodev,nosuid "$device" /mnt/pcg-games
fi
test -f /mnt/pcg-games/steamapps/appmanifest_$appid.acf
chown gaming:gaming /mnt/pcg-games
chown -R gaming:gaming /mnt/pcg-games/steamapps
if [[ -e /run/browser-seed/isolated-multivm ]]; then
    # Steam requires a writable install path for integrity checks. The
    # writable path is backed by the private overlay over the read-only image.
    game='Grand Theft Auto V'
    if [[ $appid == 3240220 ]]; then game+=' Enhanced'; fi
    source="$lower/steamapps/common/$game"
    target="/mnt/pcg-games/steamapps/common/$game"
    [[ -d $source && ! -L $source && -d $target && ! -L $target ]]
    runuser -u gaming -- test -x "$target"
    runuser -u gaming -- test -w "$target"
    if [[ $appid == 271590 ]]; then
        runuser -u gaming -- test -r "$target/PlayGTAV.exe"
    fi
fi
test -x /usr/games/steam
steam_root=/home/gaming/.steam/debian-installation
install -d -m 0700 -o gaming -g gaming /home/gaming/.steam "$steam_root" "$steam_root/steamapps"
manifest=/mnt/pcg-games/steamapps/appmanifest_$appid.acf
size=$(awk '$1=="\"SizeOnDisk\"" {gsub(/"/,"",$2); print $2}' "$manifest")
[[ $size =~ ^[0-9]+$ ]]
library_config="$steam_root/steamapps/libraryfolders.vdf"
if [[ ! -e $library_config && ! -L $library_config ]]; then
    install -m 0600 -o gaming -g gaming /dev/stdin "$library_config" <<VDF
"libraryfolders"
{
    "0"
    {
        "path" "$steam_root"
        "apps" {}
    }
    "1"
    {
        "path" "/mnt/pcg-games"
        "apps"
        {
            "$appid" "$size"
        }
    }
}
VDF
fi
restore="$(dirname -- "$0")/gta-restore.json"
if [[ -f $restore ]]; then
    [[ $appid == 3240220 && ! -L $restore ]]
    # Steam uses this library's compatdata. Restore only the allowlisted slots
    # before creating the Steam autostart entry.
    install -d -m 0700 -o gaming -g gaming /mnt/pcg-games/steamapps/compatdata/3240220
    runuser -u gaming -- env HOME=/home/gaming /usr/bin/python3 \
        "$(dirname -- "$0")/gta-save-files.py" restore <"$restore"
    echo GAMING_VAULT_RESTORED >/dev/ttyS0
fi
runuser -u gaming -- env HOME=/home/gaming bash "$(dirname -- "$0")/install-steam-bootstrap.sh"
steam_exec=/usr/games/steam
native_packages=/run/browser-seed/qa-gta-packages
if [[ -d $native_packages && -r /run/browser-seed/qa-selkies-rust.deb ]] &&
   (cd "$native_packages" && sha256sum -c --status SHA256SUMS &&
    timeout 25s dpkg -i ./*.deb >/dev/null); then
    install -d -m 0700 -o gaming -g gaming /dev/shm/pcg-gta-native
    steam_exec='/usr/bin/env MANGOHUD=1 MANGOHUD_CONFIG=autostart_log=3,log_interval=0,log_duration=1790,output_folder=/dev/shm/pcg-gta-native,alpha=0.0,background_alpha=0.0,permit_upload=0 /usr/games/steam'
fi
install -m 0644 -o gaming -g gaming /dev/stdin /home/gaming/.config/autostart/pcg-pilot-steam.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=Steam
Exec=$steam_exec steam://nav/games/details/$appid
Terminal=false
DESKTOP
