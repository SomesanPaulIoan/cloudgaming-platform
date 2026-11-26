#!/bin/bash
# One clean Steam update per stable release. Player sessions are never a payload source.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
cache="$PWD/runtime/steam-client-cache"
mkdir -p "$cache"
exec 9>"$cache/refresh.lock"
flock -n 9 || exit 0
manifest=$(curl -fsS --max-time 20 https://client-update.steamstatic.com/steam_client_steamrt64)
version=$(awk -F '"' '$2=="version"{print $4;exit}' <<< "$manifest")
[[ $version =~ ^[0-9]{10}$ ]]
image="$cache/steam-client-$version-r2.img"
if [[ ! -f $image ]]; then
    work=$(mktemp -d "$PWD/runtime/browser-refresh.steam.XXXXXXXX")
    trap 'rm -rf -- "$work"' EXIT
    if ! PCG_STEAM_BUILD_WORK="$work" bash guest/build-browser-refresh.sh /var/lib/libvirt/images/gaming-pilot/golden-browser-v2.qcow2; then
        if [[ -f $work/serial.log ]]; then tail -50 "$work/serial.log" >&2; fi
        exit 1
    fi
    exported=$(sudo -n bash scripts/export-steam-client-cache.sh "$work/ready.qcow2" "$cache")
    [[ $exported == "$image" ]]
fi
bash scripts/publish-steam-client-cache.sh "$image"
