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
mount -o nodev,nosuid "$device" /mnt/pcg-games
test -f /mnt/pcg-games/steamapps/appmanifest_$appid.acf
chown gaming:gaming /mnt/pcg-games
chown -R gaming:gaming /mnt/pcg-games/steamapps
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
install -m 0644 -o gaming -g gaming /dev/stdin /home/gaming/.config/autostart/pcg-pilot-steam.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=Steam
Exec=/usr/games/steam steam://nav/games/details/$appid
Terminal=false
DESKTOP
