#!/bin/bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
offline=0
webrtc=0
if [[ ${1:-} == --offline || ${1:-} == --webrtc-pilot || ${1:-} == --webrtc-rig3 || ${1:-} == --webrtc-rig3-mac || ${1:-} == --webrtc-rig3-public || ${1:-} == --webrtc-rig3-internet || ${1:-} == --webrtc-rig4-internet || ${1:-} == --webrtc-rig2-internet || ${1:-} == --webrtc-rig1-internet ]]; then
    case "$1" in --webrtc-pilot) webrtc=1 ;; --webrtc-rig3) webrtc=2 ;; --webrtc-rig3-mac) webrtc=3 ;; --webrtc-rig3-public) webrtc=4 ;; --webrtc-rig3-internet) webrtc=5 ;; --webrtc-rig4-internet) webrtc=6 ;; --webrtc-rig2-internet) webrtc=7 ;; --webrtc-rig1-internet) webrtc=8 ;; esac
    offline=1
    shift
fi
[[ ( $# == 2 || $# == 3 ) && $1 =~ ^[0-9a-f-]{36}$ && $2 =~ ^https://[a-z0-9.-]+$ ]]
work=$(mktemp -d "$PWD/runtime/browser-seed.XXXXXXXX")
mkdir "$work/seed"
cp guest/{configure-session,start-selkies,install-selkies,browser-desktop}.sh "$work/seed/"
cp guest/{make-edid,selkies-vsock}.py "$work/seed/"
cp guest/{mount-game-library.sh,gta-save-files.py,install-steam-bootstrap.sh} "$work/seed/"
cp guest/browser-session.user-data "$work/seed/user-data"
case "${3:-NVIDIA GeForce RTX 4090}" in
    'NVIDIA GeForce RTX 4080'|'NVIDIA GeForce RTX 4080 SUPER'|'NVIDIA GeForce RTX 4090'|'NVIDIA GeForce RTX 5080') ;;
    *) exit 1 ;;
esac
if (( $# == 3 )); then
    sed -i "/^    start_phase configure-desktop/a\    export PCG_EXPECTED_GPU='$3'" "$work/seed/user-data"
fi
# The browser transport uses vsock. Bring DHCP up for Steam, without gating
# desktop startup on this interface being declared online by netplan.
if ((offline)); then
    cat >"$work/seed/network-config" <<'NET'
version: 2
ethernets:
  diagnostic:
    match:
      name: "en*"
    optional: true
    dhcp4: false
    dhcp6: false
NET
    sed -i '/^      start_phase wait-for-package-network$/a\      exit 1' "$work/seed/user-data"
else
    sed '/^    dhcp4: true$/a\    optional: true' guest/stream-network-config >"$work/seed/network-config"
fi
if [[ -n ${PCG_STAGING_RIG4_EGRESS_SLOT:-} ]]; then
    (( offline && !webrtc ))
    touch "$work/seed/isolated-multivm"
    if [[ ${PCG_QA_1080P_BITRATE:-0} == 1 ]]; then
        [[ ${PCG_MULTI_VM_SEED_RIG:-} == rig4 ]]
        touch "$work/seed/qa-1080p-22"
    fi
    if [[ -n ${PCG_QA_DIRECT_PORT:-} ]]; then
        case "${PCG_MULTI_VM_SEED_RIG:-}:$PCG_QA_DIRECT_PORT" in
            rig4:5300[0-4]) ;;
            rig1:5000[0-3]|rig2:5100[0-4]|rig3:5200[0-4])
                [[ -f runtime/qa-$PCG_MULTI_VM_SEED_RIG-rust-selkies ]]
                cp runtime/selkies-package/selkies-rust-1af613f-amd64.deb "$work/seed/qa-selkies-rust.deb" ;;
            *) exit 2 ;;
        esac
        if [[ ${PCG_MULTI_VM_SEED_RIG:-} == rig1 ]]; then
            printf '%s\n' '86.125.131.3' >"$work/seed/qa-direct-public-ip"
        fi
        printf '%s\n' "$PCG_QA_DIRECT_PORT" >"$work/seed/qa-direct-port"
        cp guest/webrtc-local-probe.py "$work/seed/"
        if [[ ${PCG_QA_FRAME_TRACE:-0} == 1 ]]; then
            if [[ ${PCG_MULTI_VM_SEED_RIG:-} == rig4 && $PCG_QA_DIRECT_PORT == 53000 && -f runtime/qa-rig4-rust-selkies ]]; then
                [[ ! -f runtime/qa-rig4-bridge-preserve && ! -f runtime/qa-rig4-pacer-accrue ]]
                cp runtime/selkies-package/selkies-rust-1af613f-amd64.deb "$work/seed/qa-selkies-rust.deb"
                if [[ -f runtime/qa-rig4-nvenc-variant ]]; then
                    read -r nvenc_variant < runtime/qa-rig4-nvenc-variant
                    case "$nvenc_variant" in
                        copy-input|capture-50|preset-p1) printf '%s\n' "$nvenc_variant" > "$work/seed/qa-nvenc-variant" ;;
                        *) exit 2 ;;
                    esac
                fi
                if [[ -f runtime/qa-rig4-nvenc-timing ]]; then
                    cp runtime/selkies-package/qa-libnvidia-encode.so.1 "$work/seed/qa-libnvidia-encode.so.1"
                    if [[ -f runtime/qa-rig4-gstreamer-reference ]]; then
                        cp runtime/selkies-package/qa-gstreamer-nvenc.tar.gz "$work/seed/"
                    fi
                fi
            else
                cp guest/qa-frame-trace.py "$work/seed/"
            fi
            if [[ ${PCG_MULTI_VM_SEED_RIG:-} == rig4 && $PCG_QA_DIRECT_PORT == 53000 && -f runtime/qa-rig4-pacer-accrue ]]; then
                touch "$work/seed/qa-pacer-accrue"
            fi
            if [[ ${PCG_MULTI_VM_SEED_RIG:-} == rig4 && $PCG_QA_DIRECT_PORT == 53000 && -f runtime/qa-rig4-loop-profile ]]; then
                touch "$work/seed/qa-loop-profile"
            fi
            if [[ ${PCG_MULTI_VM_SEED_RIG:-} == rig4 && $PCG_QA_DIRECT_PORT == 53000 && -f runtime/qa-rig4-bridge-preserve ]]; then
                touch "$work/seed/qa-bridge-preserve"
            fi
        fi
        if [[ ${PCG_QA_GTA_NATIVE:-0} == 1 ]]; then
            [[ ${PCG_MULTI_VM_SEED_RIG:-} == rig2 && $PCG_QA_DIRECT_PORT == 51000 ]]
            (cd runtime/qa-gta-packages && sha256sum --check --status SHA256SUMS)
            mkdir "$work/seed/qa-gta-packages"
            cp runtime/qa-gta-packages/*.deb runtime/qa-gta-packages/SHA256SUMS "$work/seed/qa-gta-packages/"
        fi
        if [[ ${PCG_QA_RECEIVER_PLAYOUT:-0} == 1 ]]; then
            touch "$work/seed/qa-receiver-playout"
        fi
    fi
    if [[ ${PCG_QA_BOOT_PHASES:-0} == 1 ]]; then
        touch "$work/seed/boot-phase-qa"
    fi
    audio_tools=runtime/selkies-package/pulseaudio-utils_1%3a16.1+dfsg1-2ubuntu10.1_amd64.deb
    printf '%s  %s\n' '3a6ade107e69849d3d98c592c8d16844fae449aa29cfc98c7b64c7dbe36a6d29' "$audio_tools" |
        sha256sum --check --status
    cp "$audio_tools" "$work/seed/pulse-tools.deb"
    subnet=$(python3 - "$PCG_STAGING_RIG4_EGRESS_SLOT" <<'PYNET'
import sys
import os
from staging_topology import session_subnet
try:
    print(session_subnet(os.environ.get("PCG_MULTI_VM_SEED_RIG", "rig4"), sys.argv[1]))
except (KeyError, ValueError):
    raise SystemExit("Unknown multi-VM egress slot")
PYNET
)
    cat >"$work/seed/network-config" <<NET
version: 2
ethernets:
  egress:
    match:
      macaddress: "52:54:00:72:31:$PCG_STAGING_RIG4_EGRESS_SLOT"
    dhcp4: false
    dhcp6: false
    accept-ra: false
    optional: true
    addresses: [172.31.$subnet.2/30]
    routes:
      - to: default
        via: 172.31.$subnet.1
    nameservers:
      addresses: [1.1.1.1, 9.9.9.9]
NET
fi
if ((webrtc)); then
    # Isolated user-mode NIC with no default route or DNS.
    address=10.0.2.15/24
    if ((webrtc >= 3)); then address=172.29.253.2/30; fi
    sed -i "/dhcp6: false/a\    addresses: [$address]" "$work/seed/network-config"
    if ((webrtc >= 3)); then
        client_ip=100.103.226.64
        marker=rig3-tailnet-media
        if ((webrtc == 4)); then
            client_ip=${PCG_RIG3_PUBLIC_PEER:-86.124.100.90}
            python3 - "$client_ip" <<'PYIP'
from ipaddress import IPv4Address
from sys import argv
address = IPv4Address(argv[1])
if not address.is_global or address.is_multicast or str(address) == "86.125.131.3":
    raise SystemExit("Expected a routable IPv4 from another location")
PYIP
            printf '%s\n' "$client_ip" >"$work/seed/public-client"
            marker=rig3-public-media
        fi
        destination=$client_ip/32
        if ((webrtc >= 5)); then
            destination=0.0.0.0/0
            marker=rig3-public-media
            if ((webrtc == 6)); then marker=rig4-public-media; fi
            if ((webrtc == 7)); then marker=rig2-public-media; fi
            if ((webrtc == 8)); then marker=rig1-public-media; fi
        fi
        cat >>"$work/seed/network-config" <<NET
    routes:
      - to: $destination
        via: 172.29.253.1
NET
        touch "$work/seed/$marker"
    fi
    if [[ ${PCG_RIG3_STEAM_EGRESS:-0} == 1 ]]; then
        ((webrtc >= 5))
        cat >"$work/seed/network-config" <<'NET'
version: 2
ethernets:
  media:
    match:
      macaddress: "52:54:00:72:30:01"
    dhcp4: false
    dhcp6: false
    accept-ra: false
    optional: true
    addresses: [172.29.253.2/30]
    routes:
      - to: default
        via: 172.29.253.1
        table: 520
    routing-policy:
      - from: 172.29.253.2/32
        table: 520
        priority: 520
  steam:
    match:
      macaddress: "52:54:00:72:30:02"
    dhcp4: false
    dhcp6: false
    accept-ra: false
    optional: true
    addresses: [172.31.248.2/30]
    routes:
      - to: default
        via: 172.31.248.1
    nameservers:
      addresses: [1.1.1.1, 9.9.9.9]
NET
        touch "$work/seed/rig3-steam-egress"
    fi
    cp guest/webrtc-local-probe.py "$work/seed/"
    if ((webrtc == 2)); then
        # SLIRP can preserve the UDP client's source address on ingress.
        # Allow replies to the probe client, without giving the guest a default route.
        cat >>"$work/seed/network-config" <<'NET'
    routes:
      - to: 100.106.202.56/32
        via: 10.0.2.2
NET
        touch "$work/seed/rig3-tailnet-media"
    fi
fi
if [[ ${PCG_GTA_RESTORE_STDIN:-0} == 1 ]]; then
    trap 'if [[ -f $work/seed/gta-restore.json ]]; then unlink "$work/seed/gta-restore.json"; fi' EXIT
    python3 -c 'import json,sys
data = sys.stdin.buffer.read(33 * 1024 * 1024 + 1)
assert len(data) <= 33 * 1024 * 1024 and isinstance(json.loads(data), dict)
sys.stdout.buffer.write(data)' >"$work/seed/gta-restore.json"
fi
cp runtime/selkies-package/selkies-2.2.1-ubuntu24.04-amd64.deb "$work/seed/selkies.deb"
printf '%s\n' "$1" >"$work/seed/session"
printf '%s\n' "$2" >"$work/seed/origin"
printf 'instance-id: %s\nlocal-hostname: pcgaming-browser\n' "$1" >"$work/seed/meta-data"
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --mount "type=bind,src=$work,dst=/build" --workdir /build \
  private-cloud-gaming/qemu-builder:local genisoimage -quiet -output browser.iso -volid CIDATA -joliet -rock seed
printf '%s\n' "$work/browser.iso"
