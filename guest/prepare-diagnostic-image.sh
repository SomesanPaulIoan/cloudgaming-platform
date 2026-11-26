#!/bin/bash
# Prepare a disposable local-only derivative. The production base stays read-only.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
[[ $# == 1 ]]
golden=$(realpath -- "$1")
[[ -f $golden && $(stat -c %a "$golden") == 444 ]]
work=$(mktemp -d "$PWD/runtime/diagnostic-image.XXXXXXXX")
mkdir "$work/seed"
printf 'instance-id: %s\nlocal-hostname: pcg-diagnostic-build\n' "$(basename "$work")" >"$work/seed/meta-data"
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
cat >"$work/seed/user-data" <<'CLOUD'
#cloud-config
users: []
ssh_pwauth: false
disable_root: true
runcmd:
  - |
    set -eu
    systemctl mask systemd-networkd-wait-online.service
    cloud-init clean --logs --machine-id --seed --configs ssh_config
    rm -f /etc/ssh/ssh_host_*
    sync
    echo PCG_DIAGNOSTIC_IMAGE_OK >/dev/ttyS0
    systemctl poweroff
CLOUD
echo "Building diagnostic image at $work"
docker run --rm --device /dev/kvm --group-add "$(stat -c %g /dev/kvm)" \
    --network none --cpus 4 --memory 8g --user "$(id -u):$(id -g)" \
    --cap-drop ALL --security-opt no-new-privileges \
    --mount "type=bind,src=$work,dst=/build" \
    --mount "type=bind,src=$golden,dst=/input/golden.qcow2,readonly" \
    --workdir /build private-cloud-gaming/qemu-builder:local bash -euc '
    qemu-img convert -f qcow2 -O qcow2 /input/golden.qcow2 golden.qcow2
    genisoimage -quiet -output seed.iso -volid CIDATA -joliet -rock seed
    cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
    timeout 6m qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 4 -m 6G \
      -display none -serial file:serial.log -monitor none -no-reboot \
      -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
      -drive if=pflash,format=raw,file=vars.fd \
      -drive file=golden.qcow2,format=qcow2,if=virtio \
      -drive file=seed.iso,format=raw,media=cdrom,readonly=on \
      -nic user,model=virtio-net-pci,restrict=on,ipv6=off
    grep -qx PCG_DIAGNOSTIC_IMAGE_OK <(tr -d "\r" < serial.log)
    qemu-img check golden.qcow2
    chmod 0444 golden.qcow2
'
printf '%s\n' "$work/golden.qcow2"
