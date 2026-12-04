#!/bin/bash
set -euo pipefail
seed=/run/browser-seed
session=$(cat "$seed/session")
origin=$(cat "$seed/origin")
uid=$(id -u gaming)
runtime=/run/user/$uid
player=(runuser -u gaming --)
player_environment=(runuser -u gaming --preserve-environment --)
if [[ -e $seed/isolated-multivm ]]; then
    player+=(/usr/bin/setpriv --no-new-privs --)
    player_environment+=(/usr/bin/setpriv --no-new-privs --)
fi
for _ in {1..45}; do
    e=$("${player[@]}" env XDG_RUNTIME_DIR="$runtime" DBUS_SESSION_BUS_ADDRESS="unix:path=$runtime/bus" systemctl --user show-environment 2>/dev/null || true)
    display=$(printf '%s\n' "$e" | sed -n 's/^DISPLAY=//p')
    xauth=$(printf '%s\n' "$e" | sed -n 's/^XAUTHORITY=//p')
    if [[ -n $display && -n $xauth ]] && pgrep -u "$uid" -x gnome-shell >/dev/null &&
        "${player[@]}" env DISPLAY="$display" XAUTHORITY="$xauth" xrandr --current >/dev/null 2>&1; then
        ready=1
        break
    fi
    sleep 2
done
[[ ${ready:-0} == 1 ]]
export HOME=/home/gaming DISPLAY="$display" XAUTHORITY="$xauth" XDG_RUNTIME_DIR="$runtime" DBUS_SESSION_BUS_ADDRESS="unix:path=$runtime/bus"
# The browser gateway controls access to this autologin account.
"${player_environment[@]}" gsettings set org.gnome.desktop.screensaver lock-enabled false
"${player_environment[@]}" gsettings set org.gnome.desktop.session idle-delay 'uint32 0'
export SELKIES_LOCAL=1
if [[ -f $seed/webrtc-local-probe.py ]]; then export PCG_WEBRTC_LOCAL_PROBE=1; fi
if [[ -f $seed/rig3-tailnet-media ]]; then export PCG_WEBRTC_RIG3_TAILNET=1; fi
if [[ -f $seed/rig3-public-media ]]; then export PCG_WEBRTC_RIG3_PUBLIC=1; fi
if [[ -f $seed/rig2-public-media ]]; then export PCG_WEBRTC_RIG2_PUBLIC=1; fi
if [[ -f $seed/rig1-public-media ]]; then export PCG_WEBRTC_RIG1_PUBLIC=1; fi
if [[ -f $seed/rig4-public-media ]]; then export PCG_WEBRTC_RIG4_PUBLIC=1; fi
exec "${player_environment[@]}" env SELKIES_LOCAL=1 bash "$seed/start-selkies.sh" "$session" "$origin" "$origin" standard
