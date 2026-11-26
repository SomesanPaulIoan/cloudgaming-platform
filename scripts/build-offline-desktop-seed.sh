#!/bin/bash
# Seed for an Ubuntu GPU probe with no guest NIC.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
[[ $# == 1 ]]
case "$1" in
    'NVIDIA GeForce RTX 4080'|'NVIDIA GeForce RTX 4080 SUPER'|'NVIDIA GeForce RTX 4090'|'NVIDIA GeForce RTX 5080') ;;
    *) exit 1 ;;
esac
work=$(mktemp -d "$PWD/runtime/desktop-seed.XXXXXXXX")
mkdir "$work/seed"
cp guest/{configure-session.sh,make-edid.py,probe-stream.sh} "$work/seed/"
sed "s@    bash /run/desktop-seed/configure-session.sh@    export PCG_EXPECTED_GPU='$1'\n    bash /run/desktop-seed/configure-session.sh@;s@    set -eu@    set -eu\n    exec >/dev/ttyS0 2>\&1@" \
    guest/desktop-smoke.user-data >"$work/seed/user-data"
printf 'instance-id: %s\nlocal-hostname: pcg-desktop-offline\n' "$(basename "$work")" >"$work/seed/meta-data"
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" --mount "type=bind,src=$work,dst=/build" --workdir /build \
    private-cloud-gaming/qemu-builder:local genisoimage -quiet -output desktop.iso -volid CIDATA -joliet -rock seed
printf '%s\n' "$work/desktop.iso"
