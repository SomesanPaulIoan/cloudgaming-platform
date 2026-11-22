#!/bin/bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
[[ $# == 1 ]]
python3 - "$1" <<'PY'
import ipaddress, sys
assert ipaddress.IPv4Address(sys.argv[1]) in ipaddress.IPv4Network("192.0.2.25/10")
PY
work=$(mktemp -d "$PWD/runtime/stream-seed.XXXXXXXX")
mkdir "$work/seed"
cp guest/{configure-session,prepare-tailnet,publish-sunshine,probe-stream}.sh "$work/seed/"
cp guest/make-edid.py "$work/seed/"
cp guest/stream-session.user-data "$work/seed/user-data"
cp guest/stream-network-config "$work/seed/network-config"
cp runtime/stream-packages/tailscale_1.104.7_amd64.deb "$work/seed/tailscale.deb"
sha256sum "$work/seed/tailscale.deb" | awk '{print $1}' >"$work/seed/tailscale.sha256"
printf '%s\n' "$1" >"$work/seed/client-ip"
printf 'instance-id: %s\nlocal-hostname: pcgaming-rig2-stream\n' "$(basename "$work")" >"$work/seed/meta-data"
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --mount "type=bind,src=$work,dst=/build" \
  --workdir /build private-cloud-gaming/qemu-builder:local \
  genisoimage -quiet -output stream.iso -volid CIDATA -joliet -rock seed
printf '%s\n' "$work/stream.iso"
