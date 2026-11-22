#!/bin/bash
# Run as the existing desktop user inside the disposable Ubuntu guest.
set -euo pipefail
[[ $EUID != 0 && $# == 4 && -n ${DISPLAY:-} && -n ${XDG_RUNTIME_DIR:-} ]]
systemd-detect-virt --quiet --vm
session=$1
origin=$2
dashboard=$3
profile=$4
[[ $session =~ ^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$ ]]
[[ $origin == https://* && $dashboard == https://* ]]
if [[ ${SELKIES_LOCAL:-0} == 1 ]]; then
    address=127.0.0.1
else
    address=$(tailscale ip -4)
    ip -4 -o addr show dev tailscale0 | awk -v ip="$address/32" '$4==ip { ok=1 } END {exit !ok}'
fi
case "$profile" in
    standard) size=1920x1080; fps=60; bitrate=15000 ;;
    quality) size=2560x1440; fps=60; bitrate=42000 ;;
    refresh) size=1920x1080; fps=120; bitrate=50000 ;;
    *) exit 2 ;;
esac
xrandr --output DP-0 --mode "$size" --rate "$fps"
xrandr --current | awk -v mode="$size" -v rate="$fps"     '$1==mode {for(i=2;i<=NF;i++) if ($i ~ /\*/ && ($i+0) >= rate-0.1 && ($i+0) <= rate+0.1) ok=1} END {exit !ok}'
export PULSE_SERVER="unix:$XDG_RUNTIME_DIR/pulse/native"
transport=(--mode=websockets)
if [[ ${PCG_WEBRTC_LOCAL_PROBE:-0} == 1 ]]; then
    [[ $address == 127.0.0.1 && ${SELKIES_LOCAL:-0} == 1 ]]
    media_port=52000
    if [[ ${PCG_WEBRTC_RIG2_PUBLIC:-0} == 1 ]]; then media_port=51000; fi
    if [[ ${PCG_WEBRTC_RIG1_PUBLIC:-0} == 1 || ${PCG_WEBRTC_RIG4_PUBLIC:-0} == 1 ]]; then media_port=50000; fi
    transport=(--mode=webrtc --webrtc-udp-mux-port="$media_port" --webrtc-ice-lite=true --stun-host=)
    if [[ ${PCG_WEBRTC_RIG4_PUBLIC:-0} == 1 ]]; then
        transport+=(--webrtc-public-ip=192.0.2.27)
    elif [[ ${PCG_WEBRTC_RIG3_TAILNET:-0} == 1 ]]; then
        transport+=(--webrtc-public-ip=192.0.2.23)
    elif [[ ${PCG_WEBRTC_RIG1_PUBLIC:-0} == 1 || ${PCG_WEBRTC_RIG3_PUBLIC:-0} == 1 || ${PCG_WEBRTC_RIG2_PUBLIC:-0} == 1 ]]; then
        transport+=(--webrtc-public-ip=192.0.2.21)
    fi
fi
bitrate_setting="$bitrate-$bitrate"
if [[ $profile == standard && ${SELKIES_LOCAL:-0} == 1 ]]; then
    # Keep the startup target while allowing adjustment in Selkies' settings.
    bitrate_setting="$bitrate,8000-25000"
fi
exec selkies --addr="$address" --port=8080 "${transport[@]}" \
    --enable-dual-mode=false --enable-basic-auth=false --enable-https=false \
    --subfolder="/s/$session" --allowed-origins="$origin" --frame-ancestors="$dashboard" \
    --encoder=h264enc --use-cpu=false --framerate="$fps-$fps" \
    --video-bitrate="$bitrate_setting" --backpressure-queue-size=3 \
    --enable-resize=false --uinput-gamepad=true --enable-binary-clipboard=false \
    --clipboard-seamless=false --file-transfers=none --printing-enabled=false \
    --ui-sidebar-show-sharing=false --ui-sidebar-show-apps=false
