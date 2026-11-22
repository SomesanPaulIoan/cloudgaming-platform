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
    sed -i "/^    phase=configure-desktop/a\    export PCG_EXPECTED_GPU='$3'" "$work/seed/user-data"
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
    sed -i '/^      phase=wait-for-package-network$/a\      exit 1' "$work/seed/user-data"
else
    sed '/^    dhcp4: true$/a\    optional: true' guest/stream-network-config >"$work/seed/network-config"
fi
if ((webrtc)); then
    # Isolated user-mode NIC with no default route or DNS.
    address=10.0.2.15/24
    if ((webrtc >= 3)); then address=172.29.253.2/30; fi
    sed -i "/dhcp6: false/a\    addresses: [$address]" "$work/seed/network-config"
    if ((webrtc >= 3)); then
        client_ip=192.0.2.30
        marker=rig3-tailnet-media
        if ((webrtc == 4)); then
            client_ip=${PCG_RIG3_PUBLIC_PEER:-192.0.2.27}
            python3 - "$client_ip" <<'PYIP'
from ipaddress import IPv4Address
from sys import argv
address = IPv4Address(argv[1])
if not address.is_global or address.is_multicast or str(address) == "192.0.2.21":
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
      - to: 192.0.2.26/32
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
