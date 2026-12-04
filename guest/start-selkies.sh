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
if [[ -e /run/browser-seed/isolated-multivm ]]; then
    # A GPU passthrough VM can start without any selectable HDMI sink.
    # Keep game audio on a session-local Pulse sink in that case.
    for _ in {1..15}; do
        if pactl info >/dev/null 2>&1; then break; fi
        sleep 1
    done
    sink=$(pactl get-default-sink 2>/dev/null || true)
    if [[ -z $sink ]] || ! pactl list short sinks | awk -v sink="$sink" '$2 == sink { found=1 } END { exit !found }'; then
        pactl load-module module-null-sink sink_name=pcg_session \
            sink_properties=device.description=CloudGaming >/dev/null
        pactl set-default-sink pcg_session
    fi
fi
transport=(--mode=websockets)
if [[ -r /run/browser-seed/qa-direct-port ]]; then
    read -r media_port </run/browser-seed/qa-direct-port
    [[ $address == 127.0.0.1 ]]
    case "$media_port" in
        5000[0-4]) public_ip=86.124.100.90 ;;
        5100[0-4]|5200[0-4]) public_ip=86.125.131.3 ;;
        *) exit 2 ;;
    esac
    if [[ -r /run/browser-seed/qa-direct-public-ip ]]; then
        [[ $media_port == 5000[0-3] ]]
        read -r public_ip </run/browser-seed/qa-direct-public-ip
        [[ $public_ip == 86.125.131.3 ]]
    fi
    transport=(--mode=webrtc --webrtc-udp-mux-port="$media_port" --webrtc-ice-lite=true --stun-host=
               --webrtc-public-ip="$public_ip")
elif [[ ${PCG_WEBRTC_LOCAL_PROBE:-0} == 1 ]]; then
    [[ $address == 127.0.0.1 && ${SELKIES_LOCAL:-0} == 1 ]]
    media_port=52000
    if [[ ${PCG_WEBRTC_RIG2_PUBLIC:-0} == 1 ]]; then media_port=51000; fi
    if [[ ${PCG_WEBRTC_RIG1_PUBLIC:-0} == 1 || ${PCG_WEBRTC_RIG4_PUBLIC:-0} == 1 ]]; then media_port=50000; fi
    transport=(--mode=webrtc --webrtc-udp-mux-port="$media_port" --webrtc-ice-lite=true --stun-host=)
    if [[ ${PCG_WEBRTC_RIG4_PUBLIC:-0} == 1 ]]; then
        transport+=(--webrtc-public-ip=86.124.100.90)
    elif [[ ${PCG_WEBRTC_RIG3_TAILNET:-0} == 1 ]]; then
        transport+=(--webrtc-public-ip=100.123.210.104)
    elif [[ ${PCG_WEBRTC_RIG1_PUBLIC:-0} == 1 || ${PCG_WEBRTC_RIG3_PUBLIC:-0} == 1 || ${PCG_WEBRTC_RIG2_PUBLIC:-0} == 1 ]]; then
        transport+=(--webrtc-public-ip=86.125.131.3)
    fi
fi
if [[ $profile == standard && -r /run/browser-seed/qa-1080p-22 ]]; then
    bitrate=22000
fi
bitrate_setting="$bitrate-$bitrate"
if [[ $profile == standard && ${SELKIES_LOCAL:-0} == 1 ]]; then
    # Keep the startup target while allowing adjustment in Selkies' settings.
    bitrate_setting="$bitrate,8000-25000"
fi
engine=selkies
engine_options=()
if [[ -f /run/browser-seed/qa-selkies-rust.deb ]]; then
    [[ -f /run/browser-seed/isolated-multivm && ${media_port:-} =~ ^(5000[0-3]|5100[0-4]|5200[0-4])$ && $address == 127.0.0.1 ]]
    engine=/opt/pcg-selkies-rust/opt/selkies/bin/selkies
    engine_options=(--wm=false --wayland=false --microphone-enabled=false --webcam-enabled=false
                    --enable-clipboard=false --pelorus=false --enable-metrics-http=false)
    if [[ -r /run/browser-seed/qa-nvenc-variant ]]; then
        read -r variant </run/browser-seed/qa-nvenc-variant
        case "$variant" in
            copy-input) export PIXELFLUX_NVENC_DIRECT=0 ;;
            capture-50) fps=50 ;;
            preset-p1)
                [[ -f /opt/pcg-qa-nvenc/libnvidia-encode.so.1 ]]
                export PCG_QA_NVENC_P1=1 ;;
            *) exit 2 ;;
        esac
    fi
    if [[ -f /opt/pcg-qa-nvenc/libnvidia-encode.so.1 ]]; then
        export LD_LIBRARY_PATH="/opt/pcg-qa-nvenc${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    fi
fi
exec "$engine" "${engine_options[@]}" --addr="$address" --port=8080 "${transport[@]}" \
    --enable-dual-mode=false --enable-basic-auth=false --enable-https=false \
    --subfolder="/s/$session" --allowed-origins="$origin" --frame-ancestors="$dashboard" \
    --encoder=h264enc --use-cpu=false --framerate="$fps-$fps" \
    --video-bitrate="$bitrate_setting" --backpressure-queue-size=3 \
    --enable-resize=false --uinput-gamepad=true --enable-binary-clipboard=false \
    --clipboard-seamless=false --file-transfers=none --printing-enabled=false \
    --ui-sidebar-show-sharing=false --ui-sidebar-show-apps=false
